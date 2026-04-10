# ===== social_app/views.py =====

import requests  # Para hacer peticiones HTTP a Facebook API
import json
from django.shortcuts import render, redirect  # Funciones de Django para renderizar templates y redirigir
from django.contrib.auth.decorators import login_required  # Decorador para proteger vistas que requieren login
from django.conf import settings  # Acceso a configuración de settings.py
from django.http import JsonResponse  # Para respuestas en formato JSON
from django.contrib.auth.models import User
from django.contrib.auth import login, logout  # Para manejar las sesiones de usuario en Django
from .models import FacebookAccount, FacebookPost  # Nuestros modelos

# ============================================
# VISTA 0: Página de Inicio
# ============================================
def inicio(request):
    """
    Muestra la página principal con el botón de login con Facebook.
    Si el usuario ya está autenticado, lo redirige al dashboard.
    """
    if request.user.is_authenticated:
        return redirect('dashboard')
    
    return render(request, 'login.html')

# ============================================
# VISTA 1: Iniciar Login con Facebook
# ============================================
def facebook_login(request):
    """
    Redirige al usuario a Facebook para que autorice nuestra aplicación.
    Flujo OAuth 2.0 - Paso 1: Authorization Request
    """
    auth_url = "https://www.facebook.com/v18.0/dialog/oauth?"
    auth_url += f"client_id={settings.FACEBOOK_APP_ID}"
    auth_url += f"&redirect_uri={settings.FACEBOOK_REDIRECT_URI}"
    auth_url += "&scope=email,public_profile,pages_show_list,pages_read_engagement,pages_manage_posts"
    auth_url += "&response_type=code"
    
    return redirect(auth_url)

# ============================================
# VISTA 2: Callback de Facebook (Procesar Autorización)
# ============================================
def facebook_callback(request):
    """
    Esta función se ejecuta cuando Facebook redirige al usuario de vuelta a nuestra app.
    Intercambia el código por el token y crea/actualiza al usuario.
    """
    code = request.GET.get('code')
    
    if not code:
        error_description = request.GET.get('error_description', 'Usuario canceló la autorización')
        return render(request, 'error.html', {
            'error': 'No se recibió código de autorización',
            'detalle': error_description
        })
    
    token_url = "https://graph.facebook.com/v18.0/oauth/access_token"
    params = {
        'client_id': settings.FACEBOOK_APP_ID,
        'client_secret': settings.FACEBOOK_APP_SECRET,
        'redirect_uri': settings.FACEBOOK_REDIRECT_URI,
        'code': code,
    }
    
    response = requests.get(token_url, params=params)
    token_data = response.json()
    
    if 'error' in token_data:
        return render(request, 'error.html', {
            'error': 'Error al obtener token de Facebook',
            'detalle': token_data.get('error_description', 'Error desconocido')
        })
    
    access_token = token_data.get('access_token')
    
    me_url = "https://graph.facebook.com/v18.0/me"
    user_params = {
        'fields': 'id,name,email,picture.type(large)',
        'access_token': access_token,
    }
    
    user_response = requests.get(me_url, params=user_params)
    user_data = user_response.json()
    
    if 'error' in user_data:
        return render(request, 'error.html', {
            'error': 'Error al obtener datos del usuario',
            'detalle': user_data.get('error', {}).get('message', 'Error desconocido')
        })
    
    # ⚠️ SOLUCIÓN DEFINITIVA CONTRA DATAERROR:
    # Usamos la URL corta de redirección de Facebook (aprox 60 caracteres).
    # Esta URL cabe perfectamente en el límite original de 200 caracteres de la base de datos.
    foto_url_segura = f"https://graph.facebook.com/{user_data['id']}/picture?type=large"

    try:
        facebook_account = FacebookAccount.objects.get(facebook_id=user_data['id'])
        facebook_account.access_token = access_token
        facebook_account.nombre = user_data['name']
        facebook_account.email = user_data.get('email', '')
        facebook_account.foto_perfil = foto_url_segura
        facebook_account.save()
        
    except FacebookAccount.DoesNotExist:
        if request.user.is_authenticated:
            django_user = request.user
        else:
            username = f"fb_{user_data['id']}"
            django_user, created = User.objects.get_or_create(
                username=username,
                defaults={
                    'email': user_data.get('email', ''),
                    'first_name': user_data['name'].split()[0] if user_data['name'] else '',
                }
            )
        
        facebook_account = FacebookAccount.objects.create(
            user=django_user,
            facebook_id=user_data['id'],
            access_token=access_token,
            nombre=user_data['name'],
            email=user_data.get('email', ''),
            foto_perfil=foto_url_segura,
        )
    
    # Iniciar sesión del usuario
    login(request, facebook_account.user, backend='django.contrib.auth.backends.ModelBackend')
    
    return redirect('dashboard')

# ============================================
# VISTA 3: Dashboard de Usuario
# ============================================
@login_required
def dashboard(request):
    """
    Muestra el panel principal con información del usuario y sus publicaciones recientes.
    """
    try:
        facebook_account = FacebookAccount.objects.get(user=request.user)
        posts = FacebookPost.objects.filter(account=facebook_account)[:10]
        
        total_posts = FacebookPost.objects.filter(account=facebook_account).count()
        total_likes = sum(post.likes for post in posts)
        total_comentarios = sum(post.comentarios for post in posts)
        
        context = {
            'facebook_account': facebook_account,
            'posts': posts,
            'total_posts': total_posts,
            'total_likes': total_likes,
            'total_comentarios': total_comentarios,
        }
        
        return render(request, 'dashboard.html', context)
        
    except FacebookAccount.DoesNotExist:
        return redirect('facebook_login')

# ============================================
# VISTA 4: Publicar en Facebook
# ============================================
@login_required
def publicar_facebook(request):
    """
    Publica en una PÁGINA de Facebook usando el token específico de la página.
    """
    if request.method == 'POST':
        mensaje = request.POST.get('mensaje', '').strip()
        
        if not mensaje:
            return render(request, 'publicar.html', {'error': 'El mensaje no puede estar vacío'})
        
        try:
            account = FacebookAccount.objects.get(user=request.user)
            
            pages_url = "https://graph.facebook.com/v18.0/me/accounts"
            pages_params = {'access_token': account.access_token}
            
            pages_response = requests.get(pages_url, params=pages_params)
            pages_data = pages_response.json()
            
            if 'error' in pages_data:
                return render(request, 'publicar.html', {
                    'error': f"Error de Facebook: {pages_data['error']['message']}",
                    'detalle': 'Necesitas autorizar el permiso "pages_manage_posts"'
                })
            
            if not pages_data.get('data'):
                return render(request, 'publicar.html', {
                    'error': 'No administras ninguna Página de Facebook',
                    'detalle': 'Facebook ya NO permite publicar en perfiles personales.'
                })
            
            primera_pagina = pages_data['data'][0]
            page_id = primera_pagina['id']
            page_access_token = primera_pagina['access_token']
            page_name = primera_pagina['name']
            
            post_url = f"https://graph.facebook.com/v18.0/{page_id}/feed"
            data = {
                'message': mensaje,
                'access_token': page_access_token,
            }
            
            response = requests.post(post_url, data=data)
            post_data = response.json()
            
            if 'error' in post_data:
                return render(request, 'publicar.html', {
                    'error': f"Error de publicación: {post_data['error']['message']}",
                    'detalle': 'Revisa los permisos de tu app en Facebook Developers'
                })
            
            FacebookPost.objects.create(
                account=account,
                mensaje=mensaje,
                post_id=post_data.get('id', ''),
                estado='publicado',
            )
            
            post_facebook_url = f"https://www.facebook.com/{post_data.get('id', '').replace('_', '/posts/')}"
            
            return render(request, 'publicar.html', {
                'success': f'✅ ¡Publicación exitosa en la página "{page_name}"!',
                'post_id': post_data.get('id', ''),
                'page_name': page_name,
                'post_url': post_facebook_url,
            })
        
        except FacebookAccount.DoesNotExist:
            return redirect('facebook_login')
        except Exception as e:
            return render(request, 'publicar.html', {
                'error': f'Error inesperado: {type(e).__name__}',
                'detalle': str(e),
            })
            
    return render(request, 'publicar.html')

# ============================================
# VISTA 5: Obtener Métricas de un Post (API) CORREGIDA
# ============================================
@login_required
def actualizar_metricas_post(request, post_id):
    """
    Actualiza las métricas de una publicación consultando la Graph API con el Token de Página.
    """
    try:
        post = FacebookPost.objects.get(id=post_id, account__user=request.user)
        
        # 1. OBTENER EL PAGE ACCESS TOKEN (Igual que cuando publicas)
        pages_url = "https://graph.facebook.com/v18.0/me/accounts"
        pages_params = {'access_token': post.account.access_token}
        
        pages_response = requests.get(pages_url, params=pages_params)
        pages_data = pages_response.json()
        
        if 'data' not in pages_data or len(pages_data['data']) == 0:
            return JsonResponse({'error': 'No se encontró la página para obtener el token.'}, status=400)
            
        page_access_token = pages_data['data'][0]['access_token']
        
        # 2. CONSULTAR MÉTRICAS CON EL TOKEN CORRECTO
        insights_url = f"https://graph.facebook.com/v18.0/{post.post_id}"
        params = {
            'fields': 'reactions.summary(true),comments.summary(true),shares',
            'access_token': page_access_token,  # <--- ESTE ES EL CAMBIO CLAVE
        }
        
        response = requests.get(insights_url, params=params)
        metrics_data = response.json()
        
        # 3. MANEJO DE ERRORES EXPLÍCITO (¡Adiós a los falsos 0!)
        if 'error' in metrics_data:
            return JsonResponse({
                'success': False,
                'error_facebook': metrics_data['error']['message']
            })
        
        # 4. GUARDAR MÉTRICAS SI TODO SALIÓ BIEN
        post.likes = metrics_data.get('reactions', {}).get('summary', {}).get('total_count', 0)
        post.comentarios = metrics_data.get('comments', {}).get('summary', {}).get('total_count', 0)
        post.compartidos = metrics_data.get('shares', {}).get('count', 0)
        post.save()
        
        return JsonResponse({
            'success': True,
            'likes': post.likes,
            'comentarios': post.comentarios,
            'compartidos': post.compartidos,
        })
        
    except FacebookPost.DoesNotExist:
        return JsonResponse({'error': 'Post no encontrado'}, status=404)
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)

# ============================================
# VISTA 6: Cerrar Sesión (NUEVA)
# ============================================
@login_required
def cerrar_sesion(request):
    """
    Cierra la sesión del usuario en Django y lo devuelve a la pantalla de inicio.
    """
    logout(request)
    return redirect('inicio')