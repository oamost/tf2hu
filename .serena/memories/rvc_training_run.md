tf2hu RVC tréning futás (2026-11-24)
- Indítás: sh run/rvc_all.sh (setsid nohup); RESUME=1 a folytatáshoz (untested). Állapot: python -m run.rvc_status.
- Beállítás: --target-steps 15000 (epoch 40..500), batch 10, --cache-gpu 1, workers 2 => ~22,7 GB VRAM. batch 12 két jobbal OOM.
- Kimenet: rvc/models/<beszélő>/{model.pth,index.faiss,provenance.txt}; checkpointok thirdparty/rvc/logs/tf2hu_<beszélő>/.
- Gotcha: pkill/pgrep -f megöli a tool saját shellját, ha a parancs szövege tartalmazza a mintát: [r]vc_train alak, külön hívás.
- Gotcha: a játékban nincs VO-felirat; angol átirat = Whisper (mapping/asr_english.py, rvc_env python).
- Owner: egy pipeline-lépéssor egyszerre, nincs kézi meghallgatás (automatikus QA-kapuk), RVC-ben legjobb minőség.