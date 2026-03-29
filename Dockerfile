ARG BUILD_FROM=ghcr.io/hassio-addons/base-python:17.2.2
FROM ${BUILD_FROM}

RUN apk add --no-cache curl
RUN pip3 install --no-cache-dir requests beautifulsoup4 flask

COPY run.sh /run.sh
COPY rootfs/app /app
RUN chmod a+x /run.sh

CMD [ "/run.sh" ]
