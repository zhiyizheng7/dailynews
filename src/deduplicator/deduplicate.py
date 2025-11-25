def remove_duplicates(articles):
    seen = set()
    unique_articles = []

    for article in articles:
        identifier = (article['link'], article['title'])
        if identifier not in seen:
            seen.add(identifier)
            unique_articles.append(article)

    return unique_articles