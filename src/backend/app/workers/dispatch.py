import sys

from app.workers._runner import run_worker

if __name__ == "__main__":
    sys.exit(run_worker("dispatch"))
