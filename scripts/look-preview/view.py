import os, sys, time
sys.path.insert(0, "/falken")
from falken import view
time.sleep(4)
w, h = os.get_terminal_size()
v = {"kind": "list", "title": "Notes", "status": "12 notes", "items": [
  {"ref": "1", "text": "Team meeting, 10 Dec", "detail": "today 10:30"},
  {"ref": "2", "text": "Shopping list", "detail": "yesterday"},
  {"ref": "3", "text": "Ideas for the trip", "detail": "8 Dec"},
  {"ref": "4", "text": "Car insurance", "detail": "2 Dec"},
  {"ref": "5", "text": "Where the router password is", "detail": "28 Nov"}]}
sys.stdout.write("\x1b[?25l" + view.frame(v, w, h, framed=os.environ.get("STYLE") == "framed"))
sys.stdout.flush()
time.sleep(1000)
