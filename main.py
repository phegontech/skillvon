# main.py
import uvicorn
from app.core.logging import setup_logging

# Run global setup ONCE at startup
setup_logging()


def main():
    uvicorn.run("app.main:app", host="0.0.0.0", port=8081, reload=True)


if __name__ == "__main__":
    main()
