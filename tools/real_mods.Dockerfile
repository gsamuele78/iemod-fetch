# The box tools/real_mods.py runs each mod in (ADR-0094): python 3.14 slim,
# fixed by its digest, and unzip - some mods unpack their own files with it
# (DlcMerger), and without it fail before their condition. Built on the
# runner, which reaches Debian's mirrors; the box itself runs with no network.
FROM python:3.14-slim@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0
RUN apt-get update && apt-get install -y --no-install-recommends unzip
