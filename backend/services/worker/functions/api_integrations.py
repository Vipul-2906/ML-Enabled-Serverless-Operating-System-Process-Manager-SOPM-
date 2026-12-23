import requests
from typing import Dict, Any
import json
from urllib.parse import quote


def provider_get(url, **kwargs):
    with requests.get(url, allow_redirects=False, stream=True, **kwargs) as response:
        if response.is_redirect:
            raise ValueError('Provider returned a redirect')
        content = bytearray()
        for chunk in response.iter_content(chunk_size=8192):
            content.extend(chunk)
            if len(content) > 262144:
                raise ValueError('Provider response exceeds 256 KiB')
        return response.ok, bytes(content)

def weather_fetcher(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Fetch weather data for a city"""
    try:
        city = payload.get('city', 'London')
        ok, content = provider_get(f'https://wttr.in/{quote(str(city), safe="")}?format=j1', timeout=5)
        
        if ok:
            data = json.loads(content)
            current = data['current_condition'][0]
            return {
                'success': True,
                'city': city,
                'temperature_c': current['temp_C'],
                'temperature_f': current['temp_F'],
                'condition': current['weatherDesc'][0]['value'],
                'humidity': current['humidity'],
                'wind_speed_kmph': current['windspeedKmph']
            }
        else:
            return {'success': False, 'error': 'Failed to fetch weather'}
    except Exception as e:
        return {'success': False, 'error': str(e)}

def url_shortener_info(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Get info about a URL (mock - returns metadata)"""
    try:
        url = payload.get('url', '')
        import hashlib
        short_code = hashlib.md5(url.encode()).hexdigest()[:6]
        
        return {
            'success': True,
            'original_url': url,
            'short_code': short_code,
            'kind': 'local_preview'
        }
    except Exception as e:
        return {'success': False, 'error': str(e)}

def random_quote_generator(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Get a random inspirational quote"""
    try:
        ok, content = provider_get('https://api.quotable.io/random', timeout=5)
        
        if ok:
            data = json.loads(content)
            return {
                'success': True,
                'quote': data['content'],
                'author': data['author'],
                'tags': data['tags']
            }
        else:
            return {'success': False, 'error': 'Failed to fetch quote'}
    except Exception as e:
        return {'success': False, 'error': str(e)}

def random_user_generator(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Generate random user data"""
    try:
        ok, content = provider_get('https://randomuser.me/api/', timeout=5)
        
        if ok:
            data = json.loads(content)['results'][0]
            return {
                'success': True,
                'name': f"{data['name']['first']} {data['name']['last']}",
                'email': data['email'],
                'username': data['login']['username'],
                'country': data['location']['country'],
                'phone': data['phone']
            }
        else:
            return {'success': False, 'error': 'Failed to generate user'}
    except Exception as e:
        return {'success': False, 'error': str(e)}

def cat_fact_fetcher(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Get a random cat fact"""
    try:
        ok, content = provider_get('https://catfact.ninja/fact', timeout=5)
        
        if ok:
            data = json.loads(content)
            return {
                'success': True,
                'fact': data['fact'],
                'length': data['length']
            }
        else:
            return {'success': False, 'error': 'Failed to fetch cat fact'}
    except Exception as e:
        return {'success': False, 'error': str(e)}

def dog_image_fetcher(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Get a random dog image URL"""
    try:
        ok, content = provider_get('https://dog.ceo/api/breeds/image/random', timeout=5)
        
        if ok:
            data = json.loads(content)
            return {
                'success': True,
                'image_url': data['message'],
                'status': data['status']
            }
        else:
            return {'success': False, 'error': 'Failed to fetch dog image'}
    except Exception as e:
        return {'success': False, 'error': str(e)}

def joke_generator(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Get a random joke"""
    try:
        ok, content = provider_get('https://official-joke-api.appspot.com/random_joke', timeout=5)
        
        if ok:
            data = json.loads(content)
            return {
                'success': True,
                'type': data['type'],
                'setup': data['setup'],
                'punchline': data['punchline']
            }
        else:
            return {'success': False, 'error': 'Failed to fetch joke'}
    except Exception as e:
        return {'success': False, 'error': str(e)}

def advice_generator(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Get random advice"""
    try:
        ok, content = provider_get('https://api.adviceslip.com/advice', timeout=5)
        
        if ok:
            data = json.loads(content)
            return {
                'success': True,
                'advice': data['slip']['advice'],
                'id': data['slip']['id']
            }
        else:
            return {'success': False, 'error': 'Failed to fetch advice'}
    except Exception as e:
        return {'success': False, 'error': str(e)}

def github_user_info(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Get GitHub user information"""
    try:
        username = payload.get('username', 'torvalds')
        ok, content = provider_get(f'https://api.github.com/users/{quote(str(username), safe="")}', timeout=5)
        
        if ok:
            data = json.loads(content)
            return {
                'success': True,
                'username': data['login'],
                'name': data.get('name'),
                'bio': data.get('bio'),
                'public_repos': data['public_repos'],
                'followers': data['followers'],
                'following': data['following']
            }
        else:
            return {'success': False, 'error': 'User not found'}
    except Exception as e:
        return {'success': False, 'error': str(e)}

def cryptocurrency_price(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Get cryptocurrency price"""
    try:
        crypto = payload.get('crypto', 'bitcoin').lower()
        currency = payload.get('currency', 'usd').lower()
        
        ok, content = provider_get(
            f'https://api.coingecko.com/api/v3/simple/price?ids={quote(str(crypto), safe="")}&vs_currencies={quote(str(currency), safe="")}',
            timeout=5
        )
        
        if ok:
            data = json.loads(content)
            if crypto in data:
                return {
                    'success': True,
                    'crypto': crypto,
                    'currency': currency,
                    'price': data[crypto][currency]
                }
            else:
                return {'success': False, 'error': 'Cryptocurrency not found'}
        else:
            return {'success': False, 'error': 'Failed to fetch price'}
    except Exception as e:
        return {'success': False, 'error': str(e)}

def country_info(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Get country information"""
    try:
        country = payload.get('country', 'usa')
        ok, content = provider_get(f'https://restcountries.com/v3.1/alpha/{quote(str(country), safe="")}', timeout=5)
        
        if ok:
            data = json.loads(content)[0]
            return {
                'success': True,
                'name': data['name']['common'],
                'capital': data.get('capital', ['N/A'])[0],
                'population': data.get('population'),
                'region': data.get('region'),
                'currency': list(data.get('currencies', {}).keys())
            }
        else:
            return {'success': False, 'error': 'Country not found'}
    except Exception as e:
        return {'success': False, 'error': str(e)}

def json_placeholder_post(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Get sample post from JSONPlaceholder"""
    try:
        post_id = payload.get('post_id', 1)
        ok, content = provider_get(f'https://jsonplaceholder.typicode.com/posts/{quote(str(post_id), safe="")}', timeout=5)
        
        if ok:
            data = json.loads(content)
            return {
                'success': True,
                'id': data['id'],
                'title': data['title'],
                'body': data['body'],
                'userId': data['userId']
            }
        else:
            return {'success': False, 'error': 'Failed to fetch post'}
    except Exception as e:
        return {'success': False, 'error': str(e)}

def bored_activity(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Get a random activity suggestion"""
    try:
        ok, content = provider_get('https://www.boredapi.com/api/activity', timeout=5)
        
        if ok:
            data = json.loads(content)
            return {
                'success': True,
                'activity': data['activity'],
                'type': data['type'],
                'participants': data['participants'],
                'price': data['price']
            }
        else:
            return {'success': False, 'error': 'Failed to fetch activity'}
    except Exception as e:
        return {'success': False, 'error': str(e)}

def gender_predictor(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Predict gender from name"""
    try:
        name = payload.get('name', 'John')
        ok, content = provider_get(f'https://api.genderize.io?name={quote(str(name), safe="")}', timeout=5)
        
        if ok:
            data = json.loads(content)
            return {
                'success': True,
                'name': data['name'],
                'gender': data.get('gender', 'unknown'),
                'probability': data.get('probability', 0)
            }
        else:
            return {'success': False, 'error': 'Failed to predict gender'}
    except Exception as e:
        return {'success': False, 'error': str(e)}

def age_predictor(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Predict age from name"""
    try:
        name = payload.get('name', 'John')
        ok, content = provider_get(f'https://api.agify.io?name={quote(str(name), safe="")}', timeout=5)
        
        if ok:
            data = json.loads(content)
            return {
                'success': True,
                'name': data['name'],
                'age': data.get('age', 'unknown'),
                'count': data.get('count', 0)
            }
        else:
            return {'success': False, 'error': 'Failed to predict age'}
    except Exception as e:
        return {'success': False, 'error': str(e)}

def nationality_predictor(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Predict nationality from name"""
    try:
        name = payload.get('name', 'John')
        ok, content = provider_get(f'https://api.nationalize.io?name={quote(str(name), safe="")}', timeout=5)
        
        if ok:
            data = json.loads(content)
            countries = data.get('country', [])[:3]  # Top 3
            
            return {
                'success': True,
                'name': data['name'],
                'predictions': [{
                    'country_id': c['country_id'],
                    'probability': c['probability']
                } for c in countries]
            }
        else:
            return {'success': False, 'error': 'Failed to predict nationality'}
    except Exception as e:
        return {'success': False, 'error': str(e)}

def public_ip_fetcher(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Get public IP address"""
    try:
        ok, content = provider_get('https://api.ipify.org?format=json', timeout=5)
        
        if ok:
            data = json.loads(content)
            return {
                'success': True,
                'ip': data['ip']
            }
        else:
            return {'success': False, 'error': 'Failed to fetch IP'}
    except Exception as e:
        return {'success': False, 'error': str(e)}
