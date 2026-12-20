-- =====================================================================
-- llm_roles.sql  -  Asistanın (sohbet kutusu) veritabanı erişim kuralları
-- schema.sql + seed.sql + indexes.sql'den sonra:
--   psql -d dershane -f llm_roles.sql
--
-- Ders notları: GRANT / ROW LEVEL SECURITY / POLICY / DO bloğu Lecture 1-9'da işlenmedi;
-- bu dosya asistan için gerekli ek. Asistanın ürettiği SQL, sitenin kendi bağlantısıyla
-- değil, role özel ve salt okunur bir veritabanı kullanıcısıyla çalışır:
--   müdür    -> dershane_ro       (her şey; users.password_hash hariç)
--   öğretmen -> dershane_teacher  (kendi dersleri ve onların katılımcıları; ödeme yok)
--   öğrenci  -> dershane_student  (kendi kaydı, ödemesi, dersleri + herkese açık dersler)
-- Bu üç kullanıcıyı llm_users.sql açar (bir kez, yönetici olarak; CONNECT,
-- default_transaction_read_only=on, statement_timeout=5s).
-- Kimlik (hangi öğrenci / öğretmen): app/assistant/runner.py kısıtlı bağlantıyı açınca, sitenin
-- kendi bağlantısıyla assistant_identity tablosuna (bağlantının pid'i, student_id, teacher_id)
-- yazar; bağlantı kapanınca satırı siler. Politikalar kimliği assistant_student_id() /
-- assistant_teacher_id() fonksiyonlarından okur. Kısıtlı kullanıcılar bu tabloya ne okuyabilir
-- ne yazabilir; bu yüzden sorgu kimliğini değiştiremez (eski set_config ayarı oturum içinden
-- değiştirilebiliyordu).
-- RLS FORCE edilmez: tablo sahibi (sitenin kendi bağlantısı) bu kurallardan etkilenmez.
-- Tekrar çalıştırılabilir: önce kendi politikalarını, fonksiyonlarını ve tablosunu siler.
-- =====================================================================

-- Önceki çalıştırmadan kalanları sil (politikalar fonksiyonlara bağlı: önce onlar).
DROP POLICY IF EXISTS ro_users               ON users;
DROP POLICY IF EXISTS ro_students            ON students;
DROP POLICY IF EXISTS ro_lessons             ON lessons;
DROP POLICY IF EXISTS ro_lesson_participants ON lesson_participants;
DROP POLICY IF EXISTS ro_payments            ON payments;
DROP POLICY IF EXISTS student_lessons             ON lessons;
DROP POLICY IF EXISTS student_lesson_participants ON lesson_participants;
DROP POLICY IF EXISTS student_students            ON students;
DROP POLICY IF EXISTS student_payments            ON payments;
DROP POLICY IF EXISTS student_users               ON users;
DROP POLICY IF EXISTS teacher_lessons             ON lessons;
DROP POLICY IF EXISTS teacher_lesson_participants ON lesson_participants;
DROP POLICY IF EXISTS teacher_students            ON students;
DROP POLICY IF EXISTS teacher_users               ON users;
DROP FUNCTION IF EXISTS assistant_student_id();
DROP FUNCTION IF EXISTS assistant_teacher_id();
DROP TABLE IF EXISTS assistant_identity;

-- Şema adı sabit değil (app_final, public, ...): search_path'teki şemaya izin verilir.
DO $$
BEGIN
    EXECUTE format('GRANT USAGE ON SCHEMA %I TO dershane_ro, dershane_teacher, dershane_student',
                   current_schema());
END
$$;

-- ---------------------------------------------------------------------
-- Sütun ve tablo izinleri (yalnız SELECT)
-- ---------------------------------------------------------------------

-- Müdür: users tablosunda password_hash hariç her sütun, diğer 8 tablonun tamamı.
GRANT SELECT (user_id, email, full_name, role, created_at) ON users TO dershane_ro;
GRANT SELECT ON students, teachers, subjects, teacher_subjects, classrooms,
                lessons, lesson_participants, payments TO dershane_ro;

-- Öğretmen ve öğrenci: e-posta ve telefon yok.
GRANT SELECT (user_id, full_name, role)          ON users    TO dershane_teacher, dershane_student;
GRANT SELECT (teacher_id, user_id, hired_on)     ON teachers TO dershane_teacher, dershane_student;
GRANT SELECT (student_id, user_id, grade_level)  ON students TO dershane_teacher, dershane_student;
GRANT SELECT ON subjects, teacher_subjects, classrooms, lessons, lesson_participants
    TO dershane_teacher, dershane_student;

-- Öğrenci kendi ödemesini görebilir (satır kuralı aşağıda); öğretmen ödemeleri hiç göremez.
GRANT SELECT ON payments TO dershane_student;

-- ---------------------------------------------------------------------
-- Kimlik: assistant_identity (asistan için teknik yardımcı tablo; 9 tabloluk veri modelinin,
-- ER diyagramının parçası değildir). Bir satır = açık bir asistan bağlantısı:
--   pid = o bağlantının pg_backend_pid() değeri (PostgreSQL'in bağlantıya verdiği numara).
-- Yalnız sahibi (dershane) yazar ve okur; üç kısıtlı kullanıcıya hiçbir izin verilmez.
-- ---------------------------------------------------------------------
CREATE TABLE assistant_identity (
    pid         INTEGER PRIMARY KEY,
    student_id  INTEGER,
    teacher_id  INTEGER,
    created_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
REVOKE ALL ON assistant_identity FROM PUBLIC;

-- Bu bağlantının öğrenci / öğretmen numarası (yoksa NULL).
-- SECURITY DEFINER: sahibinin (dershane) izniyle çalışır, böylece kısıtlı kullanıcı tabloyu
-- okuyamasa da kendi satırını bu fonksiyonla öğrenebilir; başka bir şey öğrenemez.
-- search_path sabitlenir ve tablo adı şemayla yazılır: oturumda açılan aynı adlı geçici
-- (TEMP) bir tablo gerçeğinin yerine geçemez.
DO $$
DECLARE
    col TEXT;
BEGIN
    FOREACH col IN ARRAY ARRAY['student', 'teacher'] LOOP
        EXECUTE format(
            'CREATE FUNCTION %1$I.assistant_%2$s_id() RETURNS INTEGER
                 LANGUAGE sql STABLE SECURITY DEFINER
                 SET search_path = %1$I, pg_temp
                 AS %3$L',
            current_schema(), col,
            format('SELECT %2$I FROM %1$I.assistant_identity WHERE pid = pg_catalog.pg_backend_pid()',
                   current_schema(), col || '_id'));
    END LOOP;
END
$$;
REVOKE ALL ON FUNCTION assistant_student_id(), assistant_teacher_id() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION assistant_student_id(), assistant_teacher_id()
    TO dershane_ro, dershane_teacher, dershane_student;

-- ---------------------------------------------------------------------
-- Satır bazlı güvenlik (Row Level Security)
-- RLS açık bir tabloda, bir kullanıcı yalnız kendisi için yazılmış politikanın
-- izin verdiği satırları görür (politika yoksa hiç satır görmez).
-- ---------------------------------------------------------------------
ALTER TABLE users               ENABLE ROW LEVEL SECURITY;
ALTER TABLE students            ENABLE ROW LEVEL SECURITY;
ALTER TABLE lessons             ENABLE ROW LEVEL SECURITY;
ALTER TABLE lesson_participants ENABLE ROW LEVEL SECURITY;
ALTER TABLE payments            ENABLE ROW LEVEL SECURITY;

-- Müdür: her satır.
CREATE POLICY ro_users               ON users               FOR SELECT TO dershane_ro USING (true);
CREATE POLICY ro_students            ON students            FOR SELECT TO dershane_ro USING (true);
CREATE POLICY ro_lessons             ON lessons             FOR SELECT TO dershane_ro USING (true);
CREATE POLICY ro_lesson_participants ON lesson_participants FOR SELECT TO dershane_ro USING (true);
CREATE POLICY ro_payments            ON payments            FOR SELECT TO dershane_ro USING (true);

-- Öğrenci (kendi numarası: assistant_student_id()).
-- Özel bir dersin tek katılımcısı onu açan öğrencidir; bu yüzden lessons politikası
-- lesson_participants'a bakmaz (iki politika birbirini çağırıp döngüye girmez).
CREATE POLICY student_lessons ON lessons FOR SELECT TO dershane_student
    USING (is_public OR owner_student_id = assistant_student_id());

-- Kendi katılım satırları + herkese açık derslerin katılım satırları ("Seats 3/10").
CREATE POLICY student_lesson_participants ON lesson_participants FOR SELECT TO dershane_student
    USING (student_id = assistant_student_id()
           OR lesson_id IN (SELECT lesson_id FROM lessons WHERE is_public));

CREATE POLICY student_students ON students FOR SELECT TO dershane_student
    USING (student_id = assistant_student_id());

CREATE POLICY student_payments ON payments FOR SELECT TO dershane_student
    USING (student_id = assistant_student_id());

-- Öğretmen/müdür satırları + öğrencinin görebildiği students satırları (yalnız kendisi).
CREATE POLICY student_users ON users FOR SELECT TO dershane_student
    USING (role <> 'student' OR user_id IN (SELECT user_id FROM students));

-- Öğretmen (kendi numarası: assistant_teacher_id()).
CREATE POLICY teacher_lessons ON lessons FOR SELECT TO dershane_teacher
    USING (teacher_id = assistant_teacher_id());

-- Alt sorgular da RLS'e tabidir: "lessons" = öğretmenin kendi dersleri.
CREATE POLICY teacher_lesson_participants ON lesson_participants FOR SELECT TO dershane_teacher
    USING (lesson_id IN (SELECT lesson_id FROM lessons));

-- Yalnız kendi derslerine katılan öğrenciler.
CREATE POLICY teacher_students ON students FOR SELECT TO dershane_teacher
    USING (student_id IN (SELECT student_id FROM lesson_participants));

CREATE POLICY teacher_users ON users FOR SELECT TO dershane_teacher
    USING (role <> 'student' OR user_id IN (SELECT user_id FROM students));
