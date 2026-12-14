#!/bin/bash
# start|stop|restart|status  -  laeuft als Benutzer loxberry
BIN="REPLACELBPBINDIR"
PIDFILE="/dev/shm/weenect.pid"
LOG="REPLACELBPLOGDIR/daemon_stdout.log"

running() { [ -f "$PIDFILE" ] && kill -0 "$(cat $PIDFILE)" 2>/dev/null; }

start() {
  running && { echo "laeuft bereits"; return 0; }
  mkdir -p "$(dirname "$LOG")"
  if [ "$(id -u)" = "0" ]; then
    su loxberry -s /bin/bash -c "nohup python3 $BIN/weenect.py daemon >>$LOG 2>&1 & echo \$! > $PIDFILE"
  else
    nohup python3 "$BIN/weenect.py" daemon >>"$LOG" 2>&1 &
    echo $! > "$PIDFILE"
  fi
  echo "gestartet"
}
stop() {
  running && kill "$(cat $PIDFILE)" && sleep 1
  pkill -u loxberry -f "weenect.py daemon" 2>/dev/null
  rm -f "$PIDFILE"; echo "gestoppt"
}
case "$1" in
  start) start ;;
  stop) stop ;;
  restart) stop; start ;;
  status) running && echo "running" || echo "stopped" ;;
  *) echo "usage: $0 start|stop|restart|status"; exit 1 ;;
esac
