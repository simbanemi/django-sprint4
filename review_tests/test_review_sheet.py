"""Проверки, дополняющие исходный комплект в tests/, по бланку авторевью."""
from datetime import timedelta

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin
from django.contrib.staticfiles import finders
from django.urls import resolve, reverse
from django.utils import timezone
import pytest

from blog.forms import PostForm
from blog.models import Category, Comment, Location, Post

pytestmark = pytest.mark.django_db


@pytest.fixture
def sample():
    author = get_user_model().objects.create_user('writer+1@example.test')
    reader = get_user_model().objects.create_user('reader')
    category = Category.objects.create(title='Город', slug='city')
    time = timezone.now() - timedelta(days=1)
    post = Post.objects.create(author=author, category=category, title='Дом',
                               text='История', pub_date=time)
    return author, reader, category, post


def test_admin_and_public_assets():
    for model in (Category, Location, Post, Comment):
        assert admin.site.is_registered(model)
    assert isinstance(admin.site.get_model_admin(get_user_model()), UserAdmin)
    assert finders.find('css/bootstrap.min.css')
    assert finders.find('img/logo.png')


def test_can_publish_then_save_draft(client, sample):
    author, _, category, _ = sample
    assert PostForm().initial.get('is_published', True)
    assert 'checked' in str(PostForm()['is_published'])
    assert 'pub_date' in PostForm().fields
    assert 'author' not in PostForm().fields
    client.force_login(author)
    data = {'title': 'Тест формы', 'text': 'Текст', 'category': category.pk,
            'pub_date': '2020-03-20T12:15', 'is_published': 'on'}
    create = client.post(reverse('blog:create_post'), data=data)
    assert create.status_code == 302
    post = Post.objects.get(title=data['title'])
    assert post.author_id == author.pk and post.is_published
    del data['is_published']
    edit = client.post(reverse('blog:edit_post', args=[post.pk]), data=data)
    assert edit.status_code == 302
    post.refresh_from_db()
    assert not post.is_published


def test_author_visibility_and_comment_counts(client, sample):
    author, reader, category, post = sample
    Comment.objects.create(author=reader, post=post, text='Первый')
    Comment.objects.create(author=author, post=post, text='Второй')
    hidden_category = Category.objects.create(title='Архив', slug='archive',
                                              is_published=False)
    when = timezone.now()
    hidden_ids = []
    for kwargs in ({'is_published': False}, {'pub_date': when + timedelta(days=1)},
                   {'category': hidden_category}):
        fields = dict(author=author, category=category, title='Черновик',
                      text='Текст', pub_date=when)
        hidden_ids.append(Post.objects.create(**(fields | kwargs)).pk)
    author_url = reverse('blog:profile', args=[author.username])
    assert resolve(author_url).kwargs['username'] == author.username
    for url in (reverse('blog:index'), reverse('blog:category_posts',
                                              args=[category.slug]), author_url):
        response = client.get(url)
        assert response.status_code == 200
        assert [(p.pk, p.comment_count) for p in response.context['page_obj']] == [
            (post.pk, 2)]
    for pk in hidden_ids:
        assert client.get(reverse('blog:post_detail', args=[pk])).status_code == 404
    client.force_login(reader)
    for pk in hidden_ids:
        assert client.get(reverse('blog:post_detail', args=[pk])).status_code == 404
    client.force_login(author)
    own_posts = {p.pk: p.comment_count for p in client.get(author_url).context['page_obj']}
    assert own_posts == {post.pk: 2, **dict.fromkeys(hidden_ids, 0)}
    for pk in hidden_ids:
        assert client.get(reverse('blog:post_detail', args=[pk])).status_code == 200


def test_stable_second_page(client, sample):
    author, _, category, post = sample
    for i in range(10):
        Post.objects.create(author=author, category=category, pub_date=post.pub_date,
                            title=f'Лента {i}', text='Текст')
    page_one = client.get(reverse('blog:index')).context['page_obj']
    page_two = client.get(reverse('blog:index'), {'page': 2}).context['page_obj']
    assert len(list(page_one)) == 10
    assert [(p.pk, p.comment_count) for p in page_two] == [(post.pk, 0)]


def test_deletions_follow_model_and_author_can_read_no_category(client, sample):
    author, reader, category, post = sample
    location = Location.objects.create(name='Площадь')
    post.location = location
    post.save()
    comment = Comment.objects.create(post=post, author=reader, text='Проверка')
    location.delete()
    category.delete()
    post.refresh_from_db()
    assert post.category_id is None and post.location_id is None
    detail = reverse('blog:post_detail', args=[post.pk])
    assert client.get(detail).status_code == 404
    client.force_login(author)
    response = client.get(detail)
    assert response.status_code == 200
    assert 'Без категории' in response.content.decode()
    author.delete()
    assert not Post.objects.filter(pk=post.pk).exists()
    assert not Comment.objects.filter(pk=comment.pk).exists()
