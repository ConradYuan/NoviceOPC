#!/bin/sh
# Thin wrapper: run.py probes for an interpreter that has the dependencies, on any platform.
#     ./noviceopc.sh gui            start the editor
#     ./noviceopc.sh demo           run the teaching cases
#     ./noviceopc.sh nodes          list the process-node presets
#     ./noviceopc.sh selftest       physics self-checks
#     ./noviceopc.sh bench          drag-edge preview benchmark
set -e
here=$(dirname "$0")
for py in "$NOVICEOPC_PYTHON" python3 python; do
    if [ -n "$py" ] && command -v "$py" >/dev/null 2>&1; then
        exec "$py" "$here/run.py" "$@"
    fi
done
echo "No Python interpreter found; install python3 or set NOVICEOPC_PYTHON." >&2
exit 127
