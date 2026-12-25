#!/bin/sh
# Draws the main states of the window into a folder: tests/shots.sh DIR
out=$1; b=build/satchel-window
timeout 50 $b --shot $out/main.png 1040 720 & timeout 50 $b --shot $out/open.png 1040 720 open "${2:-14}" &
timeout 50 $b --shot $out/find.png 1040 720 find example & timeout 50 $b --shot $out/tab.png 460 720 tab 1 &
timeout 50 $b --shot $out/ask.png 1040 720 ask mac & timeout 50 $b --shot $out/toast.png 1040 720 toast Deleted & wait
