#!/system/bin/sh
# Keeps the Adreno zap shader subsystem powered for the recovery session.
# kgsl needs a615_zap ONLINE before it can submit anything, and the subsystem
# stays up only while a process holds /dev/subsys_a615_zap open.
LOG=/tmp/recovery.log
exec 3</dev/subsys_a615_zap || {
    echo "E:aera-gpu: cannot open /dev/subsys_a615_zap" >> $LOG
    exit 1
}
echo "I:aera-gpu: holding /dev/subsys_a615_zap" >> $LOG
while true; do sleep 3600; done
