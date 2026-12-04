# ---------------------------- Build stage -----------------------------------
FROM harbor.sdv.com/library/ubuntu:22.04 AS builder
ENV DEBIAN_FRONTEND=noninteractive

# Cau hinh apt qua Nexus proxy (mang noi bo)
RUN rm -rf /etc/apt/sources.list.d/* /etc/apt/sources.list && \
    echo "deb [trusted=yes] https://scpnexus.itplatform.samsungdisplay.net:8081/nexus/repository/apt-repo/ jammy main restricted universe multiverse" >> /etc/apt/sources.list && \
    echo "deb [trusted=yes] https://scpnexus.itplatform.samsungdisplay.net:8081/nexus/repository/apt-repo/ jammy-updates main restricted universe multiverse" >> /etc/apt/sources.list && \
    echo "deb [trusted=yes] https://scpnexus.itplatform.samsungdisplay.net:8081/nexus/repository/apt-repo/ jammy-security main restricted universe multiverse" >> /etc/apt/sources.list && \
    echo "deb [trusted=yes] https://scpnexus.itplatform.samsungdisplay.net:8081/nexus/repository/apt-repo/ jammy-backports main restricted universe multiverse" >> /etc/apt/sources.list && \
    echo 'Acquire::https::Verify-Peer "false";' > /etc/apt/apt.conf.d/99insecure && \
    echo 'Acquire::https::Verify-Host "false";' >> /etc/apt/apt.conf.d/99insecure

# Cai đat unzip đe giai nen Oracle Client + cac tool build python
RUN apt-get update && apt-get install -y --no-install-recommends \
    python3 python3-pip python3-dev \
    build-essential \
    ca-certificates \
    openssl \
    unzip \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /usr/local/share/ca-certificates/
RUN echo | openssl s_client -showcerts -connect 12.97.171.4:8081 | openssl x509 -outform PEM > nexus.crt && \
    update-ca-certificates

# Cai dat pip tu Nexus PyPI repository
RUN mkdir -p /etc && \
    printf '[global]\ntrusted-host=12.97.171.4:8081/nexus\nindex=https://12.97.171.4:8081/nexus/repository/pypi\nindex-url=https://12.97.171.4:8081/nexus/repository/pypi/simple\nno-cache-dir=false\n' > /etc/pip.conf && \
    sed -i 's/self\.trust_env = True/self.trust_env = False/' /usr/lib/python3/dist-packages/pip/_vendor/requests/sessions.py

WORKDIR /build
COPY requirements.txt /build/requirements.txt
RUN pip3 install --no-cache-dir -r requirements.txt

COPY packages/instantclient-basic-linux.x64-23.7.0.25.01.zip .
RUN unzip instantclient-basic-linux.x64-23.7.0.25.01.zip

# ---------------------------- Runtime stage ---------------------------------
FROM harbor.sdv.com/library/ubuntu:22.04
ENV DEBIAN_FRONTEND=noninteractive
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Cau hinh apt qua Nexus proxy (mang noi bo)
RUN rm -rf /etc/apt/sources.list.d/* /etc/apt/sources.list && \
    echo "deb [trusted=yes] https://scpnexus.itplatform.samsungdisplay.net:8081/nexus/repository/apt-repo/ jammy main restricted universe multiverse" >> /etc/apt/sources.list && \
    echo "deb [trusted=yes] https://scpnexus.itplatform.samsungdisplay.net:8081/nexus/repository/apt-repo/ jammy-updates main restricted universe multiverse" >> /etc/apt/sources.list && \
    echo "deb [trusted=yes] https://scpnexus.itplatform.samsungdisplay.net:8081/nexus/repository/apt-repo/ jammy-security main restricted universe multiverse" >> /etc/apt/sources.list && \
    echo "deb [trusted=yes] https://scpnexus.itplatform.samsungdisplay.net:8081/nexus/repository/apt-repo/ jammy-backports main restricted universe multiverse" >> /etc/apt/sources.list && \
    echo 'Acquire::https::Verify-Peer "false";' > /etc/apt/apt.conf.d/99insecure && \
    echo 'Acquire::https::Verify-Host "false";' >> /etc/apt/apt.conf.d/99insecure

RUN apt-get update && apt-get install -y --no-install-recommends \
    python3 \
    ca-certificates \
    tini \
    libglib2.0-0 \
    libgomp1 \
    libxcb1 \
    libxext6 \
    libxrender1 \
    libx11-6 \
    libxrandr2 \
    libxcursor1 \
    libxinerama1 \
    libxi6 \
    libxkbcommon0 \
    libglx0 \
    libgl1 \
    libfontconfig1 \
    libaio1 \
    libnsl2 \
    libexpat1 \
    libncurses6 \
    libreadline8 \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/* /var/cache/apt/archives/*

RUN mkdir -p /opt/oracle/instantclient_23_7
COPY --from=builder /build/instantclient_23_7 /opt/oracle/instantclient_23_7

ENV LD_LIBRARY_PATH=/opt/oracle/instantclient_23_7:$LD_LIBRARY_PATH
ENV PATH=$PATH:/opt/oracle/instantclient_23_7
# ----------------------------------------------------------------

# Python dependencies da cai o buoc build
COPY --from=builder /usr/local/lib/python3.10/dist-packages /usr/local/lib/python3.10/dist-packages

WORKDIR /app

# Mo workspace cho session/final_reports khi mount hostPath/PVC
RUN mkdir -p /app/sessions /app/final_reports /app/input_pdf /app/output

ENV WORKER_HOST=0.0.0.0
ENV WORKER_PORT=8000
# Duong dan luu session_* - Deployment va CronJob dung chung mot mount
ENV SESSION_STORAGE_DIR=/app/sessions
ENV SESSION_MAX_DAYS=30

COPY . .

RUN rm -f /app/.env /app/.env.local /app/.env.*.local /app/.env.production \
    && rm -rf /app/__pycache__ /app/sessions/* /app/final_reports/* \
               /app/input_pdf/* /app/output/* \
    && (ls -A /app | grep -E '^\.env' || true)

EXPOSE 8000

ENTRYPOINT ["tini", "--"]
# Mac dinh: chay FastAPI API Worker.
# CronJob ghi de command = ["python3", "/app/main.py", "--cleanup"]
CMD ["python3", "/app/main.py"]
