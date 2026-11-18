from backend.db import execute

async def log_activity(
    action: str,
    details: str = "",
    user_email: str = "admin@everestlimo.com",
    user_name: str = "Executive Dispatch Administrator",
    ip_address: str = "127.0.0.1",
    user_agent: str = None
):
    try:
        await execute(
            """
            INSERT INTO activity_logs (user_email, user_name, action, details, ip_address, user_agent, created_at)
            VALUES ($1, $2, $3, $4, $5, $6, CURRENT_TIMESTAMP);
            """,
            user_email, user_name, action, details, ip_address, user_agent
        )
    except Exception as e:
        print(f"[ActivityLog] Warning: Failed to insert activity log: {e}")
