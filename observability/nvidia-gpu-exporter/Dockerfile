# Built from source: the upstream image targets x86-64-v3, but the server CPUs (Xeon E5 v2) are
# Ivy Bridge. Go's default amd64 baseline (v1) runs everywhere. go-nvml loads libnvidia-ml.so at
# runtime (dlopen), so no cgo/NVML headers are needed at build time.
FROM golang:1.27-bookworm AS build
RUN git clone --depth 1 --depth 1 https://github.com/utkuozdemir/nvidia_gpu_exporter.git /src
WORKDIR /src
ENV CGO_ENABLED=0
RUN go build -trimpath -o /out/nvidia_gpu_exporter ./cmd/nvidia_gpu_exporter

FROM debian:bookworm-slim
COPY --from=build /out/nvidia_gpu_exporter /usr/bin/nvidia_gpu_exporter
ENTRYPOINT ["/usr/bin/nvidia_gpu_exporter"]
