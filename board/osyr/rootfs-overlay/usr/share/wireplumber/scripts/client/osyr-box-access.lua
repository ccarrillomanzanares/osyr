-- OSYR: the programs of the box when they may not record (osyr/box.py, MICROPHONE = False). They reach the sound
-- through a PulseAudio server of their own (osyr-box-pulse.service, /usr/share/pipewire/osyr-box-pulse.conf), whose
-- clients come with access "osyr-box". They may play sound and see the outputs; every capture node (microphones,
-- line in, cameras, virtual sources) is hidden from them, also one that appears later. pipewire's module-access
-- leaves such a client with no permission until a session manager gives some (access.legacy: the client access
-- becomes the access), and access-default.lua has no rule for "osyr-box": this script is the only one that does.
-- Every other client is left alone.

log = Log.open_topic ("s-client")

ACCESS = "osyr-box"

function isBox (client)
  local p = client.properties
  return p["pipewire.access"] == ACCESS or p["pipewire.client.access"] == ACCESS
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
    if isCapture (node) then
      client:update_permissions { [node["bound-id"]] = "-" }
    end
  end
  log:info (client, "OSYR box client " .. client["bound-id"] .. ": sound out only")
end)

nodes_om:connect ("object-added", function (om, node)
  if not isCapture (node) then
    return
  end
  for client in clients_om:iterate () do
    if isBox (client) then
      client:update_permissions { [node["bound-id"]] = "-" }
    end
  end
end)

clients_om:activate ()
nodes_om:activate ()
