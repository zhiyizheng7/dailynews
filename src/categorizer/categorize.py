def categorize_articles(articles):
    categories = {
        'Funeral': ['funeral', 'bereavement', 'memorial'],
        'Care': ['elderly', 'care', 'nursing', 'health'],
        'Travel': ['travel', 'trip', 'vacation', 'tour']
    }
    
    categorized_articles = {category: [] for category in categories.keys()}
    
    for article in articles:
        title = article.get('title', '').lower()
        for category, keywords in categories.items():
            if any(keyword in title for keyword in keywords):
                categorized_articles[category].append(article)
                break  # Stop checking after the first match
    
    return categorized_articles