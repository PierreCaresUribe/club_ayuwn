import os

bind = "0.0.0.0:" + os.environ.get("PORT", "10000")
workers = 1
worker_class = "gthread"
threads = 2
timeout = 90
graceful_timeout = 30
accesslog = "-"
errorlog = "-"
# No query strings, authorization headers or request bodies in access logs.
access_log_format = '%(h)s %(m)s %(U)s %(s)s'
# Only run this config behind Render's public-service proxy.
forwarded_allow_ips = "*"
secure_scheme_headers = {"X-FORWARDED-PROTO": "https"}
