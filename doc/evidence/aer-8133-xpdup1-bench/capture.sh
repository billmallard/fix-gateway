# XPDUP1 (AER-8133): capture one phase.  sh capture.sh <run dir> <tag> <seconds>
# Every UDP packet reaching the gateway's xplane port (DATA and RREF land on
# the same socket, udp_in 49001), and a video of the PFD's left half (the ADI,
# tapes and HSI), at the same time.
D=$1; T=$2; N=$3
sudo -n timeout "$N" tcpdump -i any -s 0 -w "$D/$T.pcap" udp dst port 49001 > "$D/$T.tcpdump.out" 2>&1 &
DISPLAY=:0 timeout $((N + 5)) ffmpeg -loglevel error -y -f x11grab -framerate 30 -video_size 1248x1080 \
    -i :0.0+0,0 -t "$N" -c:v libx264 -preset ultrafast -crf 23 -pix_fmt yuv420p "$D/$T.mp4" \
    > "$D/$T.ffmpeg.out" 2>&1
wait
sudo -n chown pyefis:pyefis "$D/$T.pcap"
ls -la "$D/$T.pcap" "$D/$T.mp4"
