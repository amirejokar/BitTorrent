"""Utility module for handling retries and backoff."""
import time
from typing import Callable, TypeVar, Optional
from functools import wraps

T = TypeVar('T')

def with_retry(max_attempts: int = 3, 
               initial_delay: float = 1.0,
               max_delay: float = 30.0,
               backoff_factor: float = 2.0) -> Callable:
    """Decorator that implements exponential backoff retry logic.

    Args:
        max_attempts: Maximum number of attempts to try
        initial_delay: Initial delay between retries in seconds
        max_delay: Maximum delay between retries
        backoff_factor: Multiplicative factor for backoff
    """
    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @wraps(func)
        def wrapper(*args, **kwargs) -> Optional[T]:
            delay = initial_delay
            last_exception = None
            
            for attempt in range(max_attempts):
                try:
                    return func(*args, **kwargs)
                except Exception as e:
                    last_exception = e
                    if attempt == max_attempts - 1:
                        raise
                    
                    # Wait before next attempt
                    time.sleep(min(delay, max_delay))
                    delay *= backoff_factor
            
            return None
        return wrapper
    return decorator
