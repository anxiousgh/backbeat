local players = game:GetService("Players")
local run_service = game:GetService("RunService")
local user_input = game:GetService("UserInputService")
local lighting = game:GetService("Lighting")
local replicated = game:GetService("ReplicatedStorage")

local lplr = players.LocalPlayer
local cam = workspace.CurrentCamera
local rng = Random.new()

local config = {
	effects = true,

	latency = 0.15,
	fov = 62,
	zoom = 14,
	blur = 14,
	shake = 2,
	color = Color3.fromRGB(204, 204, 255),
}

local count = 96
local width, height = 1020, 610
local mid = math.round(height * 0.68)
local full = mid - 25
local step = width / count

local queue = {}
local targets = table.create(40, 0)
local shown = table.create(40, 0)
local peaks = table.create(count, 0)
local held = table.create(count, 0)
local last_frame = 0

local shift = {0, 0, 0}
local swing = {0, 0, 0}
local applied = CFrame.identity
local haze = 0
local fog = 0

local screen = Instance.new("Part")
screen.Name = "viz"
screen.Anchored = true
screen.CanCollide = false
screen.CanQuery = false
screen.CastShadow = false
screen.Transparency = 1
screen.Size = Vector3.new(width / 20, height / 20, 0.1)
screen.CFrame = CFrame.new(3, 20.25, 73.2)
screen.Parent = workspace

local surface = Instance.new("SurfaceGui")
surface.Face = Enum.NormalId.Front
surface.SizingMode = Enum.SurfaceGuiSizingMode.PixelsPerStud
surface.PixelsPerStud = 20
surface.LightInfluence = 0
surface.Parent = screen

local bars = {}
local tapers = {}
for i = 1, count do
	local bar = Instance.new("Frame")
	bar.BorderSizePixel = 0
	bar.BackgroundColor3 = config.color
	bar.AnchorPoint = Vector2.new(0, 1)
	bar.Position = UDim2.fromOffset((i - 1) * step + 1.5, mid)
	bar.Parent = surface

	local mirror = bar:Clone()
	mirror.AnchorPoint = Vector2.zero
	mirror.Position = UDim2.fromOffset((i - 1) * step + 1.5, mid + 8)
	mirror.BackgroundTransparency = 0.86
	mirror.Parent = surface

	local cap = bar:Clone()
	cap.Size = UDim2.fromOffset(step - 3, 5)
	cap.Parent = surface

	local edge = math.min(i - 1, count - i) / math.floor(count * 0.15)
	tapers[i] = edge >= 1 and 1 or edge * edge * (3 - 2 * edge)
	bars[i] = {bar = bar, mirror = mirror, cap = cap, x = (i - 1) * step + 1.5}
end

local blur = Instance.new("BlurEffect")
blur.Size = 0
blur.Parent = lighting

local gui = Instance.new("ScreenGui")
gui.ResetOnSpawn = false
gui.Parent = lplr:WaitForChild("PlayerGui")

local label = Instance.new("TextLabel")
label.BackgroundTransparency = 1
label.Position = UDim2.new(0, 12, 1, -28)
label.Size = UDim2.fromOffset(400, 16)
label.Font = Enum.Font.Code
label.TextSize = 12
label.TextColor3 = Color3.new(1, 1, 1)
label.TextTransparency = 0.5
label.TextXAlignment = Enum.TextXAlignment.Left
label.Text = "[ and ] shift sync, v toggles beat effects"
label.Parent = gui

local keys = {
	[Enum.KeyCode.LeftBracket] = function()
		config.latency -= 0.02
	end,
	[Enum.KeyCode.RightBracket] = function()
		config.latency += 0.02
	end,
	[Enum.KeyCode.V] = function()
		config.effects = not config.effects
	end,
}

user_input.InputBegan:Connect(function(input, typing)
	local action = keys[input.KeyCode]
	if typing or not action then return end

	action()
	label.Text = string.format("sync %d ms   effects %s", math.round(config.latency * 1000), config.effects and "on" or "off")
end)

replicated:WaitForChild("viz").OnClientEvent:Connect(function(data)
	local raw = buffer.fromstring((data:gsub("%x%x", function(pair)
		return string.char(tonumber(pair, 16))
	end)))

	for at = 0, buffer.len(raw) - 49, 49 do
		table.insert(queue, {time = buffer.readf64(raw, at), raw = raw, at = at + 8})
	end
end)

run_service:BindToRenderStep("viz_undo", Enum.RenderPriority.Camera.Value - 1, function()
	cam.CFrame *= applied:Inverse()
end)

run_service:BindToRenderStep("viz", Enum.RenderPriority.Camera.Value + 1, function(dt)
	local now = workspace:GetServerTimeNow() - config.latency
	haze *= math.exp(-dt / 0.12)

	while queue[1] and queue[1].time <= now do
		local frame = table.remove(queue, 1)
		for band = 1, 40 do
			targets[band] = buffer.readu8(frame.raw, frame.at + band - 1) / 255
		end

		local punch = buffer.readu8(frame.raw, frame.at + 40) / 255
		if punch > 0 and now - frame.time < 0.1 then
			swing[1] += (rng:NextInteger(0, 1) * 2 - 1) * punch * 85 * rng:NextNumber(0.6, 1)
			swing[2] += punch * 85 * rng:NextNumber(0.4, 0.7)
			swing[3] += (rng:NextInteger(0, 1) * 2 - 1) * punch * 17 * rng:NextNumber(0.6, 1)
			haze = math.max(haze, punch)
		end
		last_frame = frame.time
	end

	if now - last_frame > 0.25 then
		for band = 1, 40 do
			targets[band] = 0
		end
	end

	for band = 1, 40 do
		local to = (targets[math.max(1, band - 1)] + 2 * targets[band] + targets[math.min(40, band + 1)]) / 4
		local fall = 0.06 + 0.14 * math.min(1, (band - 1) / 18)
		shown[band] += (to - shown[band]) * (1 - math.exp(-dt / (to > shown[band] and 0.04 or fall)))
	end

	for i, item in bars do
		local at = (i - 1) * 39 / (count - 1)
		local below = math.floor(at)
		local value = (shown[below + 1] + (shown[math.min(40, below + 2)] - shown[below + 1]) * (at - below)) * tapers[i]

		held[i] = value >= peaks[i] and 0 or held[i] + dt
		peaks[i] = math.max(value, peaks[i] - math.max(0, held[i] - 0.2) * 1.3 * dt)

		local bar_height = math.max(6, value * full)
		item.bar.Size = UDim2.fromOffset(step - 3, bar_height)
		item.bar.BackgroundTransparency = 0.7 - 0.7 * value
		item.mirror.Size = UDim2.fromOffset(step - 3, bar_height * 0.4)
		item.cap.Position = UDim2.fromOffset(item.x, mid - math.max(6, peaks[i] * full) - 8)
		item.cap.BackgroundTransparency = 1 - 0.8 * math.min(1, peaks[i] * 20)
	end

	local left = dt
	while left > 0 do
		local t = math.min(1 / 240, left)
		for axis = 1, 3 do
			swing[axis] -= (900 * shift[axis] + 15 * swing[axis]) * t
			shift[axis] += swing[axis] * t
		end
		left -= t
	end
	fog += (haze - fog) * (1 - math.exp(-dt / (haze > fog and 0.03 or 0.12)))

	local power = config.effects and 1 or 0
	local strength = config.shake * power
	applied = CFrame.new(shift[1] * 0.06 * strength, 0, 0) * CFrame.Angles(math.rad(shift[2] * 0.7 * strength), 0, math.rad(shift[3] * 3 * strength))
	cam.CFrame *= applied
	cam.FieldOfView = config.fov - fog * config.zoom * power
	blur.Size = fog * config.blur * power
end)
