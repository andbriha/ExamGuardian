# Optional NVIDIA GPU hosting

[Deployment prerequisites](../web-site/src/pages/start/index.mdx#production) · [Performance tests](performance.md)


The default image uses CPU PyTorch. For a first GPU trial, keep the stack on one Linux x86-64 VM with an NVIDIA GPU, a CUDA 12.6 compatible driver, Docker and the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html). Only Inference requests GPU access. Core and Inference share the `shared_images` volume for reference photos, previews and evidence. Splitting them across hosts requires shared storage and network configuration.

After configuring the production environment, TLS and model weights, add the GPU override last. Use the same Compose project name and volume configuration as the rest of the deployment.

```sh
docker compose -f compose.base.yml -f compose.production.yml -f compose.gpu.yml up -d --build
```

The override selects CUDA wheels and requires YOLO predictions on the GPU during warmup. A missing GPU or CPU-only PyTorch build prevents readiness. The CPU image remains the default without the override. Rebuild when switching modes.

## Run a benchmark

For a separate benchmark on a GPU host with the test weights volume populated, use the following commands.

```powershell
docker build --build-arg TORCH_BACKEND=cu126 -t examguardian-inference:cu126 ./Inference
pwsh -NoProfile -File tests/run-core-contracts.ps1 -Gpu -AiImage examguardian-inference:cu126 -FaceTransitions -Students 20 -Questions 100 -ChunkSeconds 15
```

GPU throughput has not been measured. The [classroom results](performance.md#full-rate-camera-processing) were collected on CPU.
