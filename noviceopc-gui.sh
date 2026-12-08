#!/bin/sh
# Double-click / desktop launcher for the graphical editor.
# Extra arguments are forwarded, e.g.  ./noviceopc-gui.sh --lang en --case dense_lines
exec "$(dirname "$0")/noviceopc.sh" gui "$@"
