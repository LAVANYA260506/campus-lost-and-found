from django.db import migrations


DEFAULT_CATEGORIES = [
    ('Electronics & Gadgets', 'Smartphones, laptops, calculators, chargers, headphones, pendrives.'),
    ('College IDs & Documents', 'College ID cards, library cards, driver licenses, project files, certificates.'),
    ('Keys & Keychains', 'Hostel keys, bike/car keys, locker keys.'),
    ('Bags & Backpacks', 'College bags, laptop sleeves, gym bags, pouches.'),
    ('Wallets & Purses', 'Wallets, coin purses, cardholders, money clips.'),
    ('Books & Stationery', 'Textbooks, lab manuals, notebooks, stationery pouches.'),
    ('Clothing & Accessories', 'Jackets, sweaters, caps, umbrellas, wristwatches, glasses.'),
    ('Sports & Fitness', 'Badminton rackets, footballs, water bottles, gym gear.'),
    ('Other / Miscellaneous', 'Items not fitting other specific campus categories.'),
]


def create_default_categories(apps, schema_editor):
    Category = apps.get_model('lostfound', 'Category')
    database = schema_editor.connection.alias

    for name, description in DEFAULT_CATEGORIES:
        Category.objects.using(database).get_or_create(
            name=name,
            defaults={'description': description},
        )


class Migration(migrations.Migration):

    dependencies = [
        ('lostfound', '0002_message_alter_category_options_alter_claim_options_and_more'),
    ]

    operations = [
        migrations.RunPython(create_default_categories, migrations.RunPython.noop),
    ]
