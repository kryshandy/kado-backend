from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("accounts", "0001_initial")]

    operations = [
        migrations.AddField("user", "email", models.EmailField(max_length=254, null=True, unique=True)),
        migrations.RenameField("logincode", "phone", "target"),
        migrations.AlterField("logincode", "target", models.CharField(db_index=True, max_length=254)),
    ]
