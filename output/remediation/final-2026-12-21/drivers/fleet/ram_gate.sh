# ram_gate.sh: the first command of a fleet's brief. An agent starts its work only with 2.5 GB of memory free (rule of the goal);
# until then it waits here, at most 110 seconds a call, and says so.
for i in 1 2 3 4 5; do
  free=$(powershell.exe -NoProfile -Command "[int]((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory/1KB)" | tr -d '\r')
  [ "$free" -ge 2560 ] && exit 0
  sleep 20
done
echo "Only $free MB of memory are free. Run the same command again until it prints your brief; start nothing else before."; exit 1
