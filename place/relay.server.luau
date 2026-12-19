local http = game:GetService("HttpService")
local replicated = game:GetService("ReplicatedStorage")

local config = {
	url = "http://localhost:8790/frames",
}

local remote = Instance.new("RemoteEvent")
remote.Name = "viz"
remote.Parent = replicated

local seq = 0

while true do
	local ok, body = pcall(http.GetAsync, http, config.url .. "?after=" .. seq)
	if ok then
		local reply = http:JSONDecode(body)
		seq = reply.seq
		if reply.data ~= "" then
			remote:FireAllClients(reply.data)
		end
	else
		warn("viz poll failed: " .. body)
	end
	task.wait(0.5)
end
