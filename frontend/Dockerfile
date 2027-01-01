# Static HTML/CSS/JS (no build step, no package.json) — the
# Firebase Web SDK and app code are loaded directly from these files, with
# real client-facing config baked into shared/config.js at build/commit time.
FROM nginx:alpine
COPY . /usr/share/nginx/html
COPY nginx-site.conf /etc/nginx/conf.d/default.conf
EXPOSE 80
