# app/proxy/ratelimit.py

import time
import threading
from fastapi import HTTPException


CAPACITY = 5.0
REFILL_RATE = 0.1
    
_buckets: dict[str, tuple[float, float]] = {}

bucket_lock = threading.Lock()

def check_rate_limit(user_id: str) -> None:
    current_time = time.monotonic()
    
    with bucket_lock:
        user_capacity, last_refill = _buckets.get(user_id, (CAPACITY, current_time))
        
        refill = (current_time - last_refill)*REFILL_RATE
        
        user_capacity += refill

        if user_capacity > CAPACITY:
            user_capacity = CAPACITY
            
        if user_capacity >= 1.0:
            _buckets[user_id] = (user_capacity-1.0, current_time)
        else:
            raise HTTPException(429, "No Request Capacity")
    