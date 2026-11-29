"""Developer-only tools that ship inside the app but are never used by it.

benchmark.py runs one measured task for scripts/device_capacity.py when the
app is started with --pgsl-benchmark-worker. People using the app never see
or reach any of this.
"""
