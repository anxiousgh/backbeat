import asyncio
import html
import json
import re
import struct
import subprocess
import time
import traceback
import urllib.request
from collections import deque
from pathlib import Path

import discord
import numpy as np
import yt_dlp
from aiohttp import web
from discord import app_commands

config = json.loads(Path(__file__).with_name("config.json").read_text())
music = Path(__file__).with_name("music")

rate = 48000
hop = 960
window = 2048
lead = 100
dt = hop / rate

hz = rate / window
blackman = np.blackman(window)
edges = 40 * 350 ** (np.arange(41) / 40)
mids = np.sqrt(edges[:-1] * edges[1:])
bands = [(int(np.ceil(a / hz)), int(np.ceil(b / hz)), m / hz) for a, b, m in zip(edges, edges[1:], mids)]
lift = 10 ** (1.5 * np.log2(mids / 40) / 20)
bounce = np.maximum(0.8, 1.5 * (1 - np.arange(40) / (2 * (mids < 150).sum())))
low = slice(round(40 / hz), round(150 / hz) + 1)

frames = deque(maxlen=500)
seq = 0

class Track(discord.AudioSource):
    def __init__(self, source):
        args = ["ffmpeg", "-loglevel", "error"]
        if "://" in source:
            args += ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5"]
        self.ffmpeg = subprocess.Popen(args + ["-i", source, "-f", "s16le", "-ar", str(rate), "-ac", "2", "pipe:1"], stdout=subprocess.PIPE)

        self.tail = np.zeros(window)
        self.smooth = np.zeros(window // 2 + 1)
        self.deep = np.zeros(40)
        self.slow = np.zeros(40)
        self.sens = 1000.0
        self.bass = np.full(10, -120.0)
        self.top = -120.0
        self.struck = -1.0
        self.ahead = deque()
        self.pending = []
        self.decoded = 0
        self.played = 0

        while len(self.ahead) < lead and self.decode():
            pass

    def decode(self):
        chunk = self.ffmpeg.stdout.read(hop * 4)
        if len(chunk) < hop * 4:
            return False

        mono = np.frombuffer(chunk, np.int16).reshape(-1, 2).mean(axis=1) / 32768
        self.tail = np.concatenate((self.tail[hop:], mono))
        mag = np.abs(np.fft.rfft(self.tail * blackman)) / window
        self.smooth = 0.5 * self.smooth + 0.5 * mag
        amp = np.maximum(self.smooth, 1e-8)

        levels = lift * np.array([np.sqrt(np.mean(amp[lo:hi] ** 2)) if hi > lo else np.interp(at, (int(at), int(at) + 1), amp[int(at):int(at) + 2]) for lo, hi, at in bands])
        quiet = levels.max() < 3e-5
        if not quiet:
            self.deep = np.where(self.deep > 0, self.deep + (levels - self.deep) * (1 - np.exp(-dt / 3)), levels)
        if self.deep.any():
            levels *= np.minimum(16, self.deep.max() / self.deep) ** 0.8

        over = levels.max() * self.sens
        if not quiet:
            self.sens *= 0.9 / over if over > 1.5 else 0.16 ** dt if over > 1 else 1.4 ** dt
        shown = np.zeros(40) if quiet else np.minimum(1, levels * self.sens) ** 0.6
        values = np.minimum(1, shown + bounce * np.maximum(0, shown - self.slow))
        self.slow += (shown - self.slow) * (1 - np.exp(-dt / 0.3))

        self.bass = np.append(self.bass[1:], 10 * np.log10(np.sum(mag[low] ** 2) + 1e-12))
        self.top = max(self.bass[-1], self.top - 3 * dt)
        peak = self.bass[-2]
        near = peak - self.top + 5

        punch = 0.0
        now = self.decoded * dt
        if self.bass[-3] < peak >= self.bass[-1] and peak - self.bass[:-2].min() > 6 and near > 0 and peak > -45 and now - self.struck > 0.2:
            self.struck = now
            punch = min(1.0, 0.5 + 0.1 * near)

        self.pending.append((self.decoded, (values * 255).astype(np.uint8).tobytes() + bytes((int(punch * 255),))))
        self.ahead.append(chunk)
        self.decoded += 1
        return True

    def read(self):
        global seq
        now = time.time()
        self.decode()

        for index, frame in self.pending:
            seq += 1
            frames.append((seq, struct.pack("<d", now + (index - self.played) * 0.02) + frame))
        self.pending.clear()

        self.played += 1
        return self.ahead.popleft() if self.ahead else b""

    def cleanup(self):
        self.ffmpeg.kill()

async def frames_route(request):
    try:
        after = int(request.query.get("after", 0))
    except ValueError:
        raise web.HTTPBadRequest(text="after must be a number")

    if after > seq:
        after = 0
    return web.json_response({"now": time.time(), "seq": seq, "data": b"".join(f for s, f in list(frames) if s > after).hex()})

app = web.Application()
app.router.add_get("/frames", frames_route)

bot = discord.Client(intents=discord.Intents.default())
tree = app_commands.CommandTree(bot)
queue = deque()
starting = asyncio.Lock()

def resolve(query):
    if Path(query).name == query and (music / query).is_file():
        return str(music / query), query

    if "open.spotify.com/" in query:
        page = urllib.request.urlopen(urllib.request.Request(query, headers={"User-Agent": "Mozilla/5.0"}), timeout=10).read().decode()
        meta = {key: html.unescape(value) for key, value in re.findall(r'<meta property="og:(title|description)" content="(.*?)"', page)}
        query = meta["description"].split(" · ")[0] + " " + meta["title"]

    with yt_dlp.YoutubeDL({"format": "bestaudio/best", "quiet": True, "noplaylist": True, "default_search": "ytsearch", "js_runtimes": {"node": {}}}) as ydl:
        info = ydl.extract_info(query, download=False)
    if "entries" in info:
        if not info["entries"]:
            raise LookupError(f"nothing found for {query}")
        info = info["entries"][0]
    return info["url"], info["title"]

async def advance(error=None):
    if error:
        print(f"playback failed: {error}")

    async with starting:
        voice = bot.get_channel(config["stage"]).guild.voice_client
        if not (queue and voice) or voice.is_playing():
            return

        track = await asyncio.to_thread(Track, queue.popleft())
        voice.play(track, after=lambda error: asyncio.run_coroutine_threadsafe(advance(error), bot.loop))

@tree.command(description="queue a song, a url or a file from the music folder")
@app_commands.default_permissions(manage_channels=True)
async def play(interaction, query: str):
    await interaction.response.defer()
    source, title = await asyncio.to_thread(resolve, query)
    queue.append(source)

    stage = bot.get_channel(config["stage"])
    if not stage.guild.voice_client:
        await stage.connect()
        if not stage.instance:
            await stage.create_instance(topic="visualizer test")
        await stage.guild.me.edit(suppress=False)

    await advance()
    await interaction.followup.send(f"queued **{title}**")

@tree.command(description="skip the current song")
@app_commands.default_permissions(manage_channels=True)
async def skip(interaction):
    if interaction.guild.voice_client:
        interaction.guild.voice_client.stop()
    await interaction.response.send_message("skipped")

@tree.command(description="clear the queue and stop")
@app_commands.default_permissions(manage_channels=True)
async def stop(interaction):
    queue.clear()
    if interaction.guild.voice_client:
        interaction.guild.voice_client.stop()
    await interaction.response.send_message("stopped")

@tree.error
async def on_error(interaction, error):
    error = getattr(error, "original", error)
    print(f"/{interaction.command.name} {vars(interaction.namespace)} failed:")
    traceback.print_exception(error)
    reply = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
    await reply(f"failed: {str(error).splitlines()[0]}")

async def main():
    discord.utils.setup_logging()
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", config["port"]).start()

    await bot.login(config["token"])
    stage = await bot.fetch_channel(config["stage"])
    tree.copy_global_to(guild=stage.guild)
    await tree.sync(guild=stage.guild)
    await bot.connect()

if __name__ == "__main__":
    asyncio.run(main())
