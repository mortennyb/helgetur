"""Gunicorn configuration for production deployment."""
import multiprocessing

bind = "0.0.0.0:10000"
workers = 2
timeout = 120
preload_app = True
