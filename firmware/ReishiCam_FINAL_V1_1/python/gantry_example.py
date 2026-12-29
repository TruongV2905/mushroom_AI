"""Example integration AFTER your gantry controller signals motion completed."""
from pathlib import Path
from reishi_client import CameraClient, QualityPolicy, capture_with_retry

def capture_at_position(mushroom_id: str, distance_cm: float):
    client=CameraClient("http://192.168.4.1")  # replace with LAN IP if configured
    outcome=capture_with_retry(client, Path("captures"), policy=QualityPolicy(),
                               size="5MP", retries=3, mushroom_id=mushroom_id,
                               distance_cm=distance_cm)
    if not outcome.accepted:
        raise RuntimeError(f"Capture rejected; inspect logs: {outcome.attempts}")
    # Pass outcome.path to your AI/Harness service only after acceptance.
    return outcome.path
