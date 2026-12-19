from django.db import migrations

TABLES = ['ledger_transaction', 'ledger_ledgerentry', 'sharing_consentevent', 'backoffice_auditlog']

CREATE = """
CREATE FUNCTION kado_ajout_seul() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'La table % est en ajout seul', TG_TABLE_NAME;
END
$$ LANGUAGE plpgsql;
""" + '\n'.join(
    f'CREATE TRIGGER ajout_seul BEFORE UPDATE OR DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION kado_ajout_seul();' for t in TABLES
)
DROP = '\n'.join(f'DROP TRIGGER ajout_seul ON {t};' for t in TABLES) + '\nDROP FUNCTION kado_ajout_seul();'


class Migration(migrations.Migration):
    """Une erreur se corrige par une écriture inverse, jamais en modifiant le passé."""

    dependencies = [('ledger', '0001_initial'), ('sharing', '0001_initial'), ('backoffice', '0001_initial')]
    operations = [migrations.RunSQL(CREATE, DROP)]
