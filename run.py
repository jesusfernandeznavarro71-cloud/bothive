import os

import uvicorn

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "12000"))
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=port,
        reload=os.environ.get("BOTHIVE_RELOAD") == "1",
        proxy_headers=True,
        forwarded_allow_ips="*",
    )
