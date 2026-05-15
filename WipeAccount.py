import requests

url = "https://paper-api.alpaca.markets/v2/account/reset"
headers = {
    "APCA-API-KEY-ID": "PKJ75D4SI6GRDMBZ6FUACGJETV",
    "APCA-API-SECRET-KEY": "o9F2yS4Nu9qAhwdRSQsfRZk5cRLD466REMUoV1SHgTv"
}
r = requests.post(url, headers=headers)
print(r.status_code, r.text)