def parse_date(date_string):
    from dateutil import parser
    return parser.parse(date_string)

def handle_timeout(func, *args, retries=3, timeout=5, **kwargs):
    import time
    for attempt in range(retries):
        try:
            return func(*args, **kwargs)
        except Exception as e:
            if attempt < retries - 1:
                time.sleep(timeout)
            else:
                raise e

def clean_text(text):
    import re
    return re.sub(r'\s+', ' ', text).strip()