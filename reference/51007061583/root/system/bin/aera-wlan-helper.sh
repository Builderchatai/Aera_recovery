#!/system/bin/sh
# Capture a Wi-Fi helper's stderr/stdout into /tmp/aera-wlan/helpers.log so a
# failed firmware bring-up can be diagnosed from recovery.log.
name="$1"
shift
mkdir -p /tmp/aera-wlan
chmod 0777 /tmp/aera-wlan 2>/dev/null
{
    echo "=== start $name: $*"
    exec "$@"
} >> /tmp/aera-wlan/helpers.log 2>&1
