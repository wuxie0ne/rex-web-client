#!/bin/sh
# Build from an already staged UI so both architectures have identical assets.
set -eu
version=$(git describe --always --dirty)
cd server
for arch in arm64 amd64; do
    file="portico-linux-$arch"
    CGO_ENABLED=0 GOOS=linux GOARCH="$arch" go build -buildvcs=false -trimpath \
        -ldflags "-s -w -X main.version=$version" -o "../dist/$file" ./cmd/portico
    (cd ../dist && sha256sum "$file" >"$file.sha256")
    echo "$file $version"
done
