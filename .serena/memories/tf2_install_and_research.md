tf2hu kutatási leletek és telepítés (2026-11-25)
- TF2 hangcsere: laza fájlok tf/custom/<név>/sound/vo/<eredeti útvonal+kiterjesztés> felülírják a stock VO-t (VPK nem kell). OWNER TAPASZTALATA: secure hivatalos szervereken is működik (a kutató sv_pure-állítása téves volt).
- Eredeti formátumok: mp3 44,1k mono 128k CBR (9168), mp3 VBR ~85k (~80), mp3 22,05k 32k (9), wav 44,1k mono (53), wav sztereó (7): ugyanabba a formátumba kódolni.
- Időillesztés: auto +-8%, határ +-15% (rubberband -3 -D), +-20% fölött soha; a helyi Drama 3 nem ad tempóvezérlést; a Heavy klipek ~40%-a >15%-kal hosszabb => needs_retake (rövidebb fordítás vagy több seed).
- Hasonlóság: SpeechBrain ECAPA-TDNN (spkrec-ecapa-voxceleb), NINCS fix küszöb: EER + z-norm a 17 karakterből.
- WER-kapu: a 0,4 túl engedékeny; hosszfüggő (1 szó CER 0,2; 2-3 szó WER 0,34; 4-8 0,25; 9+ 0,2&CER 0,15), legjobb take marad (iii8).
- Drama 3 futtatás: 8 CPU-réteg ~22,5 GB és az OOM határán (batch-ek fele elbukott), 10 réteg ~21 GB stabil, ~0,85x rt; egy hibás sor a 48-as batch-et vitte (felezéssel javítva).