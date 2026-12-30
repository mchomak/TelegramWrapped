#!/bin/sh
set -eu
while ip -4 route show default | grep -q .; do ip -4 route del default; done
while ip -6 route show default | grep -q .; do ip -6 route del default; done
exec setpriv --reuid=10001 --regid=10001 --clear-groups --bounding-set=-all --inh-caps=-all --ambient-caps=-all --no-new-privs "$@"
