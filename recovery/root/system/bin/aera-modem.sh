#!/system/bin/sh
LOG=/tmp/recovery.log
if [ ! -e /dev/subsys_modem ]; then
    echo "E:aera-modem: /dev/subsys_modem missing" >> $LOG
    exit 1
fi
exec 3</dev/subsys_modem || { echo "E:aera-modem: cannot open /dev/subsys_modem" >> $LOG; exit 1; }
echo "I:aera-modem: holding /dev/subsys_modem open" >> $LOG
while true; do sleep 86400; done
