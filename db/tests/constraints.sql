-- =====================================================================
-- tests/constraints.sql  -  Kısıt testleri (Lecture 9-D: Constraint Testing)
-- schema.sql + seed.sql çalıştırıldıktan sonra, ON_ERROR_STOP OLMADAN çalıştırın:
--   psql -d dershane -f tests/constraints.sql > tests/constraints_output.txt 2>&1
--
-- Her "T" bloğu bilerek geçersiz veri dener ve beklenen kısıt adıyla hata vermelidir.
-- T19 ve T20 başarılı olmalıdır; değişiklikleri ROLLBACK ile geri alınır
-- (Lecture 9-D: "Rollback ile test verilerini geri alma").
-- id'ler seed.sql verisine göredir. T2-T3 seed'deki aktif bir dersi kopyalar; diğer testlerin
-- tarihleri (2027) seed'den bağımsızdır, çünkü hata tarihten değil kuraldan gelir.
-- Her test, adını yazan bir SELECT ile başlar (psql'e özel komut yok; DBeaver'da da çalışır).
-- =====================================================================

SELECT 'T1 hoca vermediği branştan ders  -> fk_lessons_teacher_subject' AS test;
INSERT INTO lessons (teacher_id, subject_id, classroom_id, owner_student_id, lesson_date, slot)
VALUES (1, 10, 1, 1, '2027-03-01', 10);

SELECT 'T2 aynı hoca, aynı gün ve saatte ikinci aktif ders  -> uq_teacher_slot' AS test;
INSERT INTO lessons (teacher_id, subject_id, classroom_id, owner_student_id, lesson_date, slot)
SELECT teacher_id, subject_id, (classroom_id % 6) + 1, owner_student_id, lesson_date, slot
FROM lessons WHERE status = 'active' LIMIT 1;

SELECT 'T3 aynı sınıf, aynı gün ve saatte ikinci aktif ders  -> uq_classroom_slot' AS test;
INSERT INTO lessons (teacher_id, subject_id, classroom_id, owner_student_id, lesson_date, slot)
SELECT ts.teacher_id, ts.subject_id, l.classroom_id, l.owner_student_id, l.lesson_date, l.slot
FROM lessons l
JOIN teacher_subjects ts ON ts.teacher_id <> l.teacher_id
WHERE l.status = 'active'
  AND NOT EXISTS (SELECT 1 FROM lessons x
                  WHERE x.teacher_id = ts.teacher_id AND x.lesson_date = l.lesson_date
                    AND x.slot = l.slot AND x.status = 'active')
LIMIT 1;

SELECT 'T4 Pazar günü ders (2027-03-07 Pazar)  -> chk_lessons_not_sunday' AS test;
INSERT INTO lessons (teacher_id, subject_id, classroom_id, owner_student_id, lesson_date, slot)
VALUES (1, 1, 1, 1, '2027-03-07', 10);

SELECT 'T5 slot 20 (son ders 19:00)  -> chk_lessons_slot' AS test;
INSERT INTO lessons (teacher_id, subject_id, classroom_id, owner_student_id, lesson_date, slot)
VALUES (1, 1, 1, 1, '2027-03-01', 20);

SELECT 'T6 geçersiz rol  -> chk_users_role' AS test;
INSERT INTO users (email, password_hash, full_name, role) VALUES ('test@dershane.com', 'x', 'Test', 'admin');

SELECT 'T7 geçersiz ders durumu  -> chk_lessons_status / chk_cancel_time' AS test;
UPDATE lessons SET status = 'done' WHERE lesson_id = 1;

SELECT 'T8 iptal zamanı olmadan iptal  -> chk_cancel_time' AS test;
UPDATE lessons SET status = 'cancelled'
WHERE lesson_id = (SELECT MIN(lesson_id) FROM lessons WHERE status = 'active');

SELECT 'T9 aynı e-posta  -> uq_users_email' AS test;
INSERT INTO users (email, password_hash, full_name, role) VALUES ('mudur@dershane.com', 'x', 'X', 'principal');

SELECT 'T10 aynı branş adı  -> uq_subjects_name' AS test;
INSERT INTO subjects (name) VALUES ('Matematik');

SELECT 'T11 aynı öğrenciye ikinci ödeme  -> uq_payments_student' AS test;
INSERT INTO payments (student_id, amount) VALUES (1, 1500.00);

SELECT 'T12 ödeme tutarı 0 (öğrenci 7 ödememiş)  -> chk_payments_amount' AS test;
INSERT INTO payments (student_id, amount) VALUES (7, 0);

SELECT 'T13 dersi olan öğretmeni silmek  -> fk_lessons_teacher_subject' AS test;
DELETE FROM users WHERE user_id = (SELECT user_id FROM teachers WHERE teacher_id = 1);

SELECT 'T14 dersi olan sınıfı silmek  -> fk_lessons_classroom' AS test;
DELETE FROM classrooms WHERE classroom_id = 1;

SELECT 'T15 dersi olan branşı silmek  -> fk_lessons_teacher_subject' AS test;
DELETE FROM subjects WHERE subject_id = 2;

SELECT 'T16 kapasite 0  -> chk_capacity' AS test;
UPDATE classrooms SET capacity = 0 WHERE classroom_id = 1;

SELECT 'T17 sınıf düzeyi 13  -> chk_grade_level' AS test;
UPDATE students SET grade_level = 13 WHERE student_id = 1;

SELECT 'T18 öğretmen, dersi olan bir branşı bırakmak  -> fk_lessons_teacher_subject' AS test;
DELETE FROM teacher_subjects
WHERE (teacher_id, subject_id) = (SELECT teacher_id, subject_id FROM lessons LIMIT 1);

SELECT 'T19 iptal edilen ders saati boşaltır (BAŞARILI olmalı, sonra ROLLBACK)' AS test;
BEGIN;
-- En küçük id'li aktif dersi iptal et. Bir transaction içinde CURRENT_TIMESTAMP hep
-- aynı değeri verir; bu yüzden "cancelled_at = CURRENT_TIMESTAMP" olan tek ders,
-- az önce iptal ettiğimiz derstir (seed'deki iptallerin saati 00:00).
UPDATE lessons SET status = 'cancelled', cancelled_at = CURRENT_TIMESTAMP
WHERE lesson_id = (SELECT MIN(lesson_id) FROM lessons WHERE status = 'active');
-- Aynı öğretmen, sınıf, gün ve saate yeni ders: kısmi index iptal edilen dersi saymaz
INSERT INTO lessons (teacher_id, subject_id, classroom_id, owner_student_id, lesson_date, slot)
SELECT l.teacher_id, l.subject_id, l.classroom_id, l.owner_student_id, l.lesson_date, l.slot
FROM lessons l
WHERE l.cancelled_at = CURRENT_TIMESTAMP;
-- O saatte artık 1 aktif ders var (yeni ders)
SELECT 'T19 OK' AS test, COUNT(*) AS ayni_saatte_aktif_ders
FROM lessons l
WHERE l.status = 'active'
  AND (l.teacher_id, l.lesson_date, l.slot) IN (SELECT teacher_id, lesson_date, slot
                                                FROM lessons
                                                WHERE cancelled_at = CURRENT_TIMESTAMP);
ROLLBACK;

SELECT 'T20 dersi olmayan branş silinir ve öğretmen listelerinden çıkar (BAŞARILI olmalı, sonra ROLLBACK)' AS test;
BEGIN;
INSERT INTO subjects (name) VALUES ('Astronomi');
INSERT INTO teacher_subjects (teacher_id, subject_id)
SELECT t.teacher_id, s.subject_id
FROM teachers t
CROSS JOIN subjects s
WHERE t.teacher_id IN (1, 2) AND s.name = 'Astronomi';
SELECT 'T20 silmeden önce' AS an, COUNT(*) AS astronomi_baglantisi
FROM teacher_subjects ts
JOIN subjects s ON s.subject_id = ts.subject_id
WHERE s.name = 'Astronomi';
DELETE FROM subjects WHERE name = 'Astronomi';
-- teacher_subjects satırları ON DELETE CASCADE ile silindi: kendi branşı
-- subjects tablosunda olmayan bağlantı kalmadı
SELECT 'T20 OK' AS test, COUNT(*) AS kalan_baglanti
FROM teacher_subjects ts
WHERE ts.teacher_id IN (1, 2)
  AND NOT EXISTS (SELECT 1 FROM subjects s WHERE s.subject_id = ts.subject_id);
ROLLBACK;
