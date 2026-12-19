import asyncio
import sys
import threading
import time
from pathlib import Path

from aiohttp import web

sys.path.insert(0, str(Path(__file__).parent.parent))
import bot

if len(sys.argv) > 1:
    source = bot.resolve(sys.argv[1])[0]
else:
    source = str(Path(__file__).with_name("beat.wav"))
    if not Path(source).exists():
        sys.exit("no beat.wav yet, run tools/beat.py once")

def pump():
    while True:
        track = bot.Track(source)
        begin = time.time()
        played = 0
        while track.read():
            played += 1
            time.sleep(max(0, begin + played * 0.02 - time.time()))
        track.cleanup()

async def main():
    threading.Thread(target=pump, daemon=True).start()
    runner = web.AppRunner(bot.app, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", bot.config["port"]).start()
    await asyncio.Event().wait()

asyncio.run(main())
