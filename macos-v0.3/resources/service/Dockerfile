FROM debian:13.2
WORKDIR /app
COPY rootfs/system /system
COPY login.sh /app/workbench-login.sh
RUN chmod 0755 /system/bin/linker64 /system/bin/main /app/workbench-login.sh
EXPOSE 10020 20020
ENTRYPOINT ["/app/workbench-login.sh"]
