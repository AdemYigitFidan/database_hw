-- =====================================================================
-- llm_users.sql  -  Asistanın üç veritabanı kullanıcısını açar (bir kez)
-- Yönetici (superuser veya CREATEROLE yetkisi olan) bir kullanıcıyla, projenin
-- veritabanında çalıştırın:
--   psql -d dershane -f llm_users.sql
-- Sonra izinler ve satır kuralları için: psql -d dershane -f llm_roles.sql
--
-- Kullanıcılar (şifreler .env.example'daki ASSISTANT_DB_URL_* ile aynı):
--   dershane_ro       -> müdür
--   dershane_teacher  -> öğretmen
--   dershane_student  -> öğrenci
-- Üçü de salt okunur başlar (default_transaction_read_only = on) ve bir sorgu en
-- fazla 5 saniye sürebilir (statement_timeout). Hangi tabloyu, sütunu ve satırı
-- görebilecekleri llm_roles.sql'dedir.
--
-- Ders notları: CREATE ROLE / ALTER ROLE / GRANT ve DO bloğu Lecture 1-9'da işlenmedi;
-- bu dosya asistan için gerekli ek. Tekrar çalıştırılabilir (var olan kullanıcı yeniden
-- açılmaz, ayarları yeniden yazılır).
-- =====================================================================

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'dershane_ro') THEN
        CREATE ROLE dershane_ro LOGIN PASSWORD 'ro_dev_only';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'dershane_teacher') THEN
        CREATE ROLE dershane_teacher LOGIN PASSWORD 'teacher_dev_only';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'dershane_student') THEN
        CREATE ROLE dershane_student LOGIN PASSWORD 'student_dev_only';
    END IF;
END
$$;

ALTER ROLE dershane_ro      SET default_transaction_read_only = on;
ALTER ROLE dershane_teacher SET default_transaction_read_only = on;
ALTER ROLE dershane_student SET default_transaction_read_only = on;

ALTER ROLE dershane_ro      SET statement_timeout = '5s';
ALTER ROLE dershane_teacher SET statement_timeout = '5s';
ALTER ROLE dershane_student SET statement_timeout = '5s';

-- Veritabanının adı sabit değil: bu dosyanın çalıştığı veritabanına bağlanma izni.
DO $$
BEGIN
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO dershane_ro, dershane_teacher, dershane_student',
                   current_database());
END
$$;
