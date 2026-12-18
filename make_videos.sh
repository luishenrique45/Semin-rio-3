#!/bin/sh
# Gera os dois vídeos de teste com marca d'água (requer ffmpeg)
cd static
ffmpeg -y -f lavfi -i testsrc=size=640x360:rate=30 -f lavfi -i sine=frequency=440 -t 60 \
 -vf "drawtext=text='SINAL ANTENA OTA':fontsize=32:fontcolor=white:x=20:y=20:box=1:boxcolor=black@0.6" \
 -c:v libx264 -pix_fmt yuv420p -c:a aac -shortest ota.mp4
ffmpeg -y -f lavfi -i testsrc=size=640x360:rate=30 -f lavfi -i sine=frequency=660 -t 60 \
 -vf "drawtext=text='STREAMING INTERNET IP':fontsize=32:fontcolor=yellow:x=20:y=20:box=1:boxcolor=black@0.6" \
 -c:v libx264 -pix_fmt yuv420p -c:a aac -shortest ip.mp4
