# Paper exams and phone detection

A second camera lets the examiner see the sheet, both hands and nearby objects. Enable **Allow paper and require a second camera to record the desk** when creating the exam. The setting defaults to off. A clear scan cannot establish that the student never used a phone.

[Student instructions](../web-site/src/pages/guide/index.mdx#paper-and-a-second-camera) · [Reproduce the model comparison](#reproduce-the-model-comparison) · [Classroom load tests](performance.md)

## Rehearse before using this mode

1. Deploy the same release of Core, Qt, the examiner panel and Inference. Apply the database migrations through **DeskCameraPolicy**. Use a disposable class with at least two test students.
2. On each machine, open **Check two cameras**. The default view should show the face. The desk view should show the whole sheet and both hands, including the edges where a student could place a phone. Check detail with the intended lighting. Two camera names can refer to sensors pointing in the same direction.
3. Start the preview and confirm the live pair. An IR sensor can pass the frame check even if it cannot see the desk. Close competing camera apps and repeat the preview after a device change.
4. Run through two or more 30-second rotations. Write on the page, pause, look down and return to the screen. In a supervised rehearsal only, place a test phone at recorded times and vary its orientation. Include similar objects such as a calculator, glasses case and dark notebook.
5. Disconnect one test client from the network while keeping the app open. Restore connectivity before the deadline. Confirm that the other student's recordings and answers remain independent.
6. Submit. In the monitor, switch among the face, screen and desk views at the recorded times. Confirm that the intended student and moment are visible. Check delivery separately from model findings. Verify that the instructor can open and assess every flagged interval.

Log the device models, lighting, camera angle, resolution, duration and number of concurrent clients. For each scripted event, record whether the phone was visible to a human, whether a flag appeared and how long it took. Count missed events and false alerts per student-hour. Keep recordings under the institution's evidence handling rules.

## What was tested

Two simulated students completed the same exam against an isolated Core API and PostgreSQL database in two runs. Each sent two five-second MP4 clips for each of three streams. The first student's desk clip included a static image that the model had already detected. This deliberately tests whether the flag reaches the correct attempt. It is excluded from any claim about video detection accuracy.

| Check | Observed result in each run |
| --- | --- |
| One desk clip delayed | Only its owner's delivery was Partial. The other student's was Delivered. |
| Late clip uploaded twice | Delivery became complete. No duplicate index appeared. |
| Download and compare | All 12 files matched their uploaded bytes. |
| Separate answers | The two scores were 100 and 0 as expected. |
| Recorded review | The phone interval appeared on the intended desk clip. Blank synthetic face footage produced missing-face intervals. |

A separate local Qt check received simultaneous frames from the laptop's integrated camera and a second built-in input. It did not verify an independent overhead angle. The two-student runs used prepared media. Neither test measures a full classroom with physical cameras.

The repository regression test `test_parallel_paper_attempts_keep_all_streams_separate` in [test_core_contract.py](../tests/test_core_contract.py) exercises the delivery and scoring case using shorter disposable fixtures without the model. The Qt tests in [tst_recording.qml](../Client/tests/session/tst_recording.qml) and [upload_queue_test.cpp](../Client/tests/upload_queue_test.cpp) cover delayed recorder shutdown and reconnect delivery.

## CPU model comparison

The benchmark uses 214 COCO 2017 validation photographs labeled with at least one phone and 100 seeded control images without that label. It measures whether at least one phone was localized in each positive image. A match needs confidence of 0.50 or more and intersection over union (IoU) of at least 0.50 with a labeled phone. IoU is the area shared by the predicted and reference rectangles divided by their combined area.

| Weights | Image size setting | Images matched / 214 | Small / 130 | Medium / 47 | Large / 37 | Median | p95 | Max sampled RSS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| YOLOv8n | 640 | 59 (27.6%) | 18 | 19 | 22 | 46.2 ms | 60.0 ms | 475 MiB |
| YOLO11n | 640 | 58 (27.1%) | 14 | 20 | 24 | 51.0 ms | 65.8 ms | 479 MiB |
| YOLOv8s | 640 | 87 (40.7%) | 32 | 27 | 28 | 99.0 ms | 130.3 ms | 549 MiB |
| YOLOv8n | 960 | 59 (27.6%) | 18 | 20 | 21 | 90.4 ms | 115.6 ms | 534 MiB |

Size groups use the **largest labeled phone rectangle** in the image. Small means under 1% of image area, medium means 1% to under 5%, and large means 5% or more. Any correctly localized phone in the image counts. These custom groups differ from official COCO metrics. The four configurations each produced zero phone predictions on the 100 controls. That small control sample cannot establish a zero false-alarm rate.

**Deployment decision.** Keep YOLOv8n at 640 by default. YOLOv8s found 28 additional positive images and took about 2.15 times as long per median prediction. The recording worker and live pipeline share one detector. A slower prediction can delay other work. Evaluate YOLOv8s on real desk recordings under concurrent load before changing the deployed weights. Increasing the existing model's size setting to 960 left the overall count unchanged.

**Measurement boundary.** Each configuration ran in its own Windows process on an AMD Ryzen 7 7735HS with four PyTorch CPU threads. Python 3.13.9, PyTorch 2.12.0+cpu, Ultralytics 8.4.63, OpenCV 4.13.0 and psutil 7.2.2 were used. After three warm-up predictions, the timer covered one decoded image through the model and phone-box selection. It excluded file decoding, API requests, other models and queue delay. The p95 is the nearest-rank observation. RSS is the whole benchmark process sampled after each prediction. A single pass per configuration does not characterize timing variance, sustained memory usage or GPU throughput.

## Reproduce the model comparison

Run from the repository root with the Inference Python environment active. Use a separate data directory outside the checkout. The [benchmark script](../Inference/benchmark_phones.py) only reads local images and weights. Use trusted weights and verify the checksums below before loading them. No test photos or alternative weights are required for normal operation.

The commands below use PowerShell 7. The [COCO dataset](https://cocodataset.org/#download) provides the images. The labels archive contains normalized YOLO annotations. Keep the archive zipped. The script selects all validation files containing class 67 and samples 100 other labeled files from sorted IDs with Python seed 42.

```powershell
$data = Join-Path $env:TEMP 'examguardian-phone-evaluation'
$images = Join-Path $data 'images'
New-Item -ItemType Directory -Force -Path $images | Out-Null
$labels = Join-Path $data 'coco2017labels.zip'
$assets = 'https://github.com/ultralytics/assets/releases/download'
Invoke-WebRequest "$assets/v0.0.0/coco2017labels.zip" -OutFile $labels
$hashes = @{
    'coco2017labels.zip' = '51a5175c894a7a1010f90eb4cba613473445f02633b684ed46c0292a997d0234'
    'yolov8n.pt' = 'f59b3d833e2ff32e194b5bb8e08d211dc7c5bdf144b90d2c8412c47ccfc83b36'
    'yolo11n.pt' = '0ebbc80d4a7680d14987a577cd21342b65ecfd94632bd9a8da63ae6417644ee1'
    'yolov8s.pt' = '1f47a78bf100391c2a140b7ac73a1caae18c32779be7d310658112f7ac9aa78a'
}
Copy-Item -LiteralPath Inference/yolov8n.pt -Destination $data
foreach ($file in 'yolo11n.pt', 'yolov8s.pt') {
    Invoke-WebRequest "$assets/v8.4.0/$file" -OutFile (Join-Path $data $file)
}
foreach ($file in $hashes.Keys) {
    if ((Get-FileHash (Join-Path $data $file)).Hash -ne $hashes[$file]) {
        throw "Checksum mismatch for $file"
    }
}
$scriptPath = 'Inference/benchmark_phones.py'
$names = python $scriptPath --labels $labels --images $images
if ($LASTEXITCODE -or $names.Count -ne 314) { throw 'Unexpected validation sample' }
foreach ($name in $names) {
    $path = Join-Path $images $name
    if (!(Test-Path -LiteralPath $path)) {
        Invoke-WebRequest "https://s3.amazonaws.com/images.cocodataset.org/val2017/$name" -OutFile $path
    }
}
foreach ($file in 'yolov8n.pt', 'yolo11n.pt', 'yolov8s.pt') {
    python $scriptPath --labels $labels --images $images --weights (Join-Path $data $file)
    if ($LASTEXITCODE) { throw "Failed to evaluate $file" }
}
python $scriptPath --labels $labels --images $images --weights (Join-Path $data 'yolov8n.pt') --size 960
```

Each run prints JSON with the weight hash, timing, memory and counts. Each positive size group contains matched images followed by total images. The negative group contains images with a phone prediction followed by total controls. The command loads alternative weights only in the benchmark process. Production uses the [pinned manifest](../Inference/model-manifest.json).

## Troubleshooting a paper exam

| Symptom | Check first | Follow-up |
| --- | --- | --- |
| Preview works but start is blocked | Confirm both live views and select the paper exam. Check the client version. | Recheck the pair after plugging or unplugging equipment. |
| Second camera stops mid-exam | Note the time and contact the examiner. Preserve queued files. | Inspect the affected view, last server contact and continuation history. |
| Delivery stays Partial | Compare declared counts, indices and offsets for camera, screen and desk. | Check local retries and the server's ability to read each MP4. Never discard a pending clip to clear a warning. |
| Delivery complete, review pending | Check worker readiness and the shared paths. | Core writes jobs under the shared image directory. Inference needs read access to the recording volume and write access to the job directory. |
| No phone flagged | Inspect the original footage, scale, reflections and occlusion. | Recorded review samples about once per second. A short event can fall between samples. |
| Examiner cannot accept | Check written marks, delivery, pending analysis and unresolved observations. | Review flagged intervals and approved gaps before confirming. A DEV bypass attempt cannot be accepted. |
