-- OSYR: the programs of the box when they may not record (osyr/box.py, MICROPHONE = False). They reach the sound
-- through a PulseAudio server of their own (osyr-box-pulse.service, /usr/share/pipewire/osyr-box-pulse.conf), whose
-- clients come with access "osyr-box". They may play sound and see the outputs; every capture node (microphones,
-- line in, cameras, virtual sources) is hidden from them, also one that appears later. pipewire's module-access
-- leaves such a client with no permission until a session manager gives some (access.legacy: the client access
-- becomes the access), and access-default.lua has no rule for "osyr-box": this script is the only one that does.
-- Every other client is left alone.
-- The same script serves the one program of the box the person gave the microphone (osyr box microphone allow,
-- osyr/box.py mic_session): its own server (osyr-box-mic-pulse.service) makes its clients come with access
-- "osyr-box-mic". They get the microphones (a capture node of a real sound card or Bluetooth device, not a virtual
-- one) and every other capture node (virtual sources, duplex nodes, cameras) is hidden from them, also one that
-- appears later. A node whose kind is not clear is hidden: no microphone rather than the wrong source.

log = Log.open_topic ("s-client")

ACCESS = "osyr-box"
ACCESS_MIC = "osyr-box-mic"

function accessOf (client)
  local p = client.properties
  return p["pipewire.access"] or p["pipewire.client.access"]
end

function isBox (client)
  local a = accessOf (client)
  return a == ACCESS or a == ACCESS_MIC
end

function isMicrophone (node)
  local p = node.properties
  if (p["media.class"] or "") ~= "Audio/Source" or p["node.virtual"] == "true" then
    return false
  end
  return p["device.api"] ~= nil or p["api.alsa.path"] ~= nil or p["api.bluez5.address"] ~= nil
end

-- whether this node is hidden from this box client
function hiddenFrom (client, node)
  if not isCapture (node) then
    return false
  end
  if accessOf (client) == ACCESS_MIC and isMicrophone (node) then
    return false
  end
  return true
end

function isCapture (node)
  local c = node.properties["media.class"] or ""
  return c:find ("^Audio/Source") ~= nil or c:find ("^Audio/Duplex") ~= nil or c:find ("^Video/Source") ~= nil
end

clients_om = ObjectManager { Interest { type = "client" } }
nodes_om = ObjectManager { Interest { type = "node" } }

clients_om:connect ("object-added", function (om, client)
  if not isBox (client) then
    return
  end
  -- the default first, then each capture node taken away (two calls: a table's order is not kept)
  client:update_permissions { ["any"] = "rx" }
  for node in nodes_om:iterate () do
    if hiddenFrom (client, node) then
      client:update_permissions { [node["bound-id"]] = "-" }
    end
  end
  log:info (client, "OSYR box client " .. client["bound-id"] .. (accessOf (client) == ACCESS_MIC
    and ": sound out and the microphone" or ": sound out only"))
end)

nodes_om:connect ("object-added", function (om, node)
  if not isCapture (node) then
    return
  end
  for client in clients_om:iterate () do
    if isBox (client) and hiddenFrom (client, node) then
      client:update_permissions { [node["bound-id"]] = "-" }
    end
  end
end)

clients_om:activate ()
nodes_om:activate ()
