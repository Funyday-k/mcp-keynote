# Rebuild the archived film

Use a Mac with SF Pro, Node.js, FFmpeg and a Python environment with NumPy, SoundFile, SciPy, librosa and mlx-whisper. From this folder, run `tools/fetch_vendor.sh` for pinned GSAP. Place the [licensed audio](assets/audio/SOURCE.md) at the documented paths.

Generate Kokoro voice takes for `narration/lines-tts.json` at speeds 1.0 and 1.06 under `narration/takes/<id>.<k>.wav`. Then run the following with the voice environment active.

```sh
python3 narration/pick.py takes
python3 -I sound/music.py
python3 -I sound/mix.py
python3 -I build.py
npm run check
npm run render
ffmpeg -i renders/raw.mp4 -i assets/audio/mix.wav -map 0:v -map 1:a \
  -c:v copy -c:a aac -b:a 256k -shortest -movflags +faststart renders/mcp-keynote-v1.mp4
```

Check the 30 fps render, original mix, captions and [timing](STORYBOARD.md) together.
