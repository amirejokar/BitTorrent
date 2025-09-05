"""Rate limiting utilities for BitTorrent client."""

import time
from typing import Optional
from threading import Lock

class RateLimiter:
    """Token bucket rate limiter for controlling bandwidth usage."""
    
    def __init__(self, max_rate: float, burst: Optional[float] = None):
        """Initialize rate limiter.
        
        Args:
            max_rate: Maximum rate in bytes per second
            burst: Maximum burst size in bytes (defaults to 2x max_rate)
        """
        self.max_rate = max_rate
        self.burst = burst or (2 * max_rate)
        self.tokens = 0.0
        self.last_update = time.monotonic()
        self.lock = Lock()
    
    def update(self) -> None:
        """Update available tokens based on elapsed time."""
        now = time.monotonic()
        elapsed = now - self.last_update
        self.tokens = min(self.burst, self.tokens + elapsed * self.max_rate)
        self.last_update = now
    
    def try_acquire(self, amount: int) -> bool:
        """Try to acquire tokens for specified amount of bytes.
        
        Args:
            amount: Number of bytes to acquire tokens for
            
        Returns:
            True if tokens were acquired, False if not enough available
        """
        with self.lock:
            self.update()
            if self.tokens >= amount:
                self.tokens -= amount
                return True
            return False
    
    def acquire(self, amount: int) -> None:
        """Acquire tokens for specified amount, blocking if needed.
        
        Args:
            amount: Number of bytes to acquire tokens for
        """
        while not self.try_acquire(amount):
            # Sleep for time needed to accumulate required tokens
            sleep_time = (amount - self.tokens) / self.max_rate
            time.sleep(min(sleep_time, 0.1))  # Cap sleep at 100ms
