def fetch_google_alerts(alert_urls):
    import feedparser
    from datetime import datetime

    articles = []

    for url in alert_urls:
        feed = feedparser.parse(url)
        for entry in feed.entries:
            article = {
                'title': entry.title,
                'link': entry.link,
                'source': 'Google Alerts',
                'time': datetime(*entry.published_parsed[:6]).isoformat(),
                'summary': entry.summary if 'summary' in entry else '',
                'category': categorize_article(entry.title)  # Assuming a categorize_article function exists
            }
            articles.append(article)

    return articles

def categorize_article(title):
    keywords = {
        'Funeral': ['funeral', 'death', 'obituary'],
        'Care': ['care', 'elderly', 'assistance'],
        'Travel': ['travel', 'trip', 'vacation']
    }
    
    for category, words in keywords.items():
        if any(word in title.lower() for word in words):
            return category
    return 'Other'  # Default category if no keywords match

# Example usage
if __name__ == "__main__":
    alert_urls = [
        "https://www.google.com/alerts/feeds/15196524176395567924/11736498018159758638",
        "https://www.google.com/alerts/feeds/15196524176395567924/11910576255002064170"
    ]
    articles = fetch_google_alerts(alert_urls)
    for article in articles:
        print(article)