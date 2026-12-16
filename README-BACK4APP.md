# BotHive on Back4App Containers

1. Upload this project folder to Back4App Containers.
2. Back4App detects the `Dockerfile`.
3. Set port `12000` and health check `/healthz`.
4. Add environment variables:
   ```env
   BOTHIVE_SECRET_KEY=your-long-random-key
   BOTHIVE_ADMIN_EMAILS=jesusfernandeznavarro71@gmail.com
   BOTHIVE_DATA_DIR=/app/data
   ```
5. Deploy.

For Back4App, you can rename `Dockerfile.back4app` to `Dockerfile` to use the slim build without Node.js or ffmpeg.

The free Back4App plan is 256 MB and uses a temporary URL. Data under `/app/data` does not survive redeploys.
