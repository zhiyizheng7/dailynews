def save_markdown_output(categorized_articles, output_file):
    with open(output_file, 'w', encoding='utf-8') as f:
        for category, articles in categorized_articles.items():
            f.write(f"# {category}\n\n")
            for article in articles:
                f.write(f"## [{article['title']}]({article['link']})\n")
                f.write(f"- **Source:** {article['source']}\n")
                f.write(f"- **Published:** {article['time']}\n")
                f.write(f"- **Summary:** {article['summary']}\n\n")
            f.write("\n")  # Add a newline between categories

    print(f"Markdown output saved to {output_file}")