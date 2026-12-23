from datetime import datetime
from unittest import TestCase
from unittest.mock import patch

from sqlalchemy import create_engine

from app import app, db, MenuCategory, MenuItem, Order, OrderItem, UserAccount


class SquareCatalogSyncTest(TestCase):
    def test_sync_updates_menu_and_preserves_order_history(self):
        # Use an in-memory database and restore the app's engine after the test.
        with app.app_context():
            with patch.dict(db.engines, {None: create_engine('sqlite://')}):
                self.addCleanup(db.engines[None].dispose)
                try:
                    self.check_sync()
                finally:
                    db.session.remove()

    def check_sync(self):
        db.create_all()
        db.session.add_all([
            UserAccount(user_account_id=1, name='Test Admin', role='ADMIN'),
            MenuCategory(category_id=1, name='Espresso'),
            MenuCategory(category_id=2, name='Old Tea'),
            MenuCategory(category_id=3, name='Old Coffee', square_catalog_id='old-coffee'),
            MenuCategory(category_id=4, name='Drinks', square_catalog_id='drinks', is_active=False),
            MenuItem(menu_item_id=5, category_id=1, name='Test Latte', base_price=4),
            Order(order_id=1, status='Completed', placed_at=datetime.now(),
                  tracking_token='test-order', total=4),
            OrderItem(order_id=1, menu_item_id=5, item_name='Test Latte', quantity=1, unit_price=4),
        ])
        db.session.commit()
        client = app.test_client()
        with client.session_transaction() as session:
            session['_user_id'] = '1'

        # A differently named Square category should still link the existing Latte.
        categories = [{'id': 'coffee', 'name': 'Coffee & Espresso'},
                      {'id': 'drinks', 'name': 'Drinks'}]
        latte = {'id': 'latte', 'name': 'Test Latte', 'category_id': 'coffee', 'price': 4.25}
        tea = {'id': 'tea', 'name': 'Test Tea', 'category_id': 'coffee', 'price': 3}
        with patch('app.fetch_catalog', return_value=(categories, [latte, tea])):
            self.assertEqual(client.post('/admin/menu/sync').status_code, 303)
        self.assertEqual(MenuItem.query.filter_by(name='Test Latte').count(), 1)
        self.assertEqual(db.session.get(MenuItem, 5).base_price, 4.25)
        new_item = MenuItem.query.filter_by(square_catalog_id='tea').one()
        self.assertFalse(new_item.is_available)
        menu = client.get('/admin/menu').data
        self.assertIn(b'Test Tea', menu)
        self.assertNotIn(b'Old Tea', menu)
        self.assertNotIn(b'Old Coffee', menu)
        self.assertFalse(db.session.get(MenuCategory, 2).is_active)
        self.assertFalse(db.session.get(MenuCategory, 3).is_active)
        self.assertTrue(db.session.get(MenuCategory, 4).is_active)

        # Staff can enable the new item. Sync must preserve that choice.
        item_id = str(new_item.menu_item_id)
        self.assertEqual(client.post('/admin/menu/update', data={
            'item_id': item_id, 'available': '1',
        }).status_code, 303)
        with patch('app.fetch_catalog', return_value=(categories, [tea])):
            self.assertEqual(client.post('/admin/menu/sync').status_code, 303)
        self.assertTrue(new_item.is_available)
        self.assertFalse(db.session.get(MenuItem, 5).is_active)
        self.assertNotIn(b'Test Latte', client.get('/admin/menu').data)
        confirmation = client.get('/order-confirmation/test-order')
        self.assertEqual(confirmation.status_code, 200)
        self.assertIn(b'Test Latte', confirmation.data)
