def fetch_other_sources(keywords):
    import requests
    from bs4 import BeautifulSoup

    sources = {
        "今日頭條": "https://www.toutiao.com/search/?keyword={}",
        "搜狗微信": "https://weixin.sogou.com/weixin?type=2&query={}"
    }

    articles = []

    for keyword in keywords:
        for source_name, url_template in sources.items():
            url = url_template.format(keyword)
            try:
                response = requests.get(url)
                response.raise_for_status()
                soup = BeautifulSoup(response.text, 'html.parser')

                # 根據來源解析
                if source_name == "今日頭條":
                    for item in soup.find_all('a', class_='title-link'):
                        title = item.get_text()
                        link = item['href']
                        articles.append({
                            'title': title,
                            'link': link,
                            'source': source_name,
                            'category': 'Other',
                        })
                elif source_name == "搜狗微信":
                    for item in soup.find_all('h4'):
                        title = item.get_text()
                        link = item.find('a')['href']
                        articles.append({
                            'title': title,
                            'link': link,
                            'source': source_name,
                            'category': 'Other',
                        })
            except requests.RequestException as e:
                print(f"Error fetching from {source_name} with keyword '{keyword}': {e}")

    return articles

    # TODO: Implement fetching logic
    return []