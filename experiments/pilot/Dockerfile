FROM python:3.15.2-slim-trixie@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e
WORKDIR /srv
COPY archive.py toplist.json ./
USER 65534:65534
CMD ["python3", "-I", "archive.py"]
