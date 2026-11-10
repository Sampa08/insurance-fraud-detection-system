# Generated manually for optional part pricing fields.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('claims', '0033_add_tp_personal_injury'),
    ]

    operations = [
        migrations.AlterField(
            model_name='partprice',
            name='min_price',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=10, null=True, verbose_name='Min Repair Cost (ZMW)'),
        ),
        migrations.AlterField(
            model_name='partprice',
            name='max_price',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=10, null=True, verbose_name='Max Repair Cost (ZMW)'),
        ),
        migrations.AlterField(
            model_name='partprice',
            name='full_replacement_cost',
            field=models.DecimalField(blank=True, decimal_places=2, help_text='Total cost to replace the part with a new one', max_digits=10, null=True, verbose_name='Full Replacement Cost (ZMW)'),
        ),
    ]
