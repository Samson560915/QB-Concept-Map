import json
import requests

url = "https://www.qbreader.org/api/query"
params = {
    "q": "Beowulf",
    "searchType": "answer",
    "questionType": "tossup",
    "categories": "Literature",
    "maxReturnLength": 3,
}

res = requests.get(url, params=params, timeout=15)
print("Status:", res.status_code)
print("URL:", res.url)
print(json.dumps(res.json(), indent=2, ensure_ascii=False))