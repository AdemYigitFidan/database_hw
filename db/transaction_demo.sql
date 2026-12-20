-- =====================================================================
-- transaction_demo.sql  -  Çok adımlı ACID transaction: ders alma
-- schema.sql + seed.sql'den sonra, ON_ERROR_STOP OLMADAN çalıştırın
-- (3. senaryo bilerek hata verir):
--   psql -d dershane -f transaction_demo.sql > outputs/transaction_demo_output.txt 2>&1
-- DBeaver'da da çalışır (Execute SQL Script).
--
-- İş akışı (uygulamadaki ders alma işlemiyle aynı adımlar):
--   1) Öğrenci kayıt ücretini ödemiş mi?          (payments)
--   2) Öğrencinin o saatte başka aktif dersi var mı? (lesson_participants + lessons)
--   3) Öğretmen o branşı veriyor ve o saatte boş mu; boş bir sınıf var mı?
--   4) Dersi ekle                                   (lessons)
--   5) Dersi açan öğrenciyi katılımcı olarak ekle    (lesson_participants)
--   Adım 4 ve 5 İKİ AYRI TABLOYU değiştirir: ya ikisi birden kaydedilir (COMMIT)
--   ya hiçbiri (ROLLBACK). Yarım kalmış bir ders (katılımcısız ders) oluşamaz.
--
-- Senaryolar:
--   A) Başarılı ders alma                      -> COMMIT
--   B) Ödeme yapmamış öğrenci (iş kuralı)       -> kontrol başarısız, ROLLBACK
--   C) 1. INSERT başarılı, 2. INSERT kısıta takılır -> işlem bozulur, ROLLBACK,
--      1. INSERT de geri alınır (atomicity)
--
-- Demo değerleri (seed.sql verisi):
--   ogrenci1 (student_id 1, ödemiş), ogrenci7 (student_id 7, ödememiş),
--   hoca1 (teacher_id 1, Matematik = subject_id 1), hoca2 (teacher_id 2, Fizik = subject_id 2),
--   tarih 2030-01-07 (Pazartesi). seed.sql dersleri çalıştırma gününe göre en fazla
--   2 hafta ileriye kadar uzanır; bu yüzden bu gün her zaman boştur.
-- Ders notları: BEGIN / COMMIT / ROLLBACK, INSERT ... SELECT, EXISTS / NOT EXISTS
-- alt sorguları (Lecture 5, 7, 9). Tekrar çalıştırılabilir (0. ve 4. adım temizlik).
-- =====================================================================


-- ---------------------------------------------------------------------
-- 0) Temizlik: önceki çalıştırmadan kalan demo dersi varsa sil
--    (lesson_participants satırları ON DELETE CASCADE ile silinir)
-- ---------------------------------------------------------------------
DELETE FROM lessons
WHERE lesson_date = DATE '2030-01-07' AND slot IN (10, 11) AND teacher_id IN (1, 2);

-- Başlangıç durumu
SELECT 'başlangıç' AS an,
       (SELECT COUNT(*) FROM lessons)             AS ders_sayisi,
       (SELECT COUNT(*) FROM lesson_participants) AS katilimci_sayisi;


-- =====================================================================
-- A) Başarılı ders alma: ogrenci1, hoca1, Matematik, 2030-01-07 10:00
-- =====================================================================
BEGIN;

-- Adım 1-3: kontroller (uygulama bunlardan biri false ise ROLLBACK yapar)
SELECT EXISTS (SELECT 1 FROM payments p WHERE p.student_id = 1) AS odeme_var,
       NOT EXISTS (SELECT 1
                   FROM lesson_participants lp
                   JOIN lessons l ON l.lesson_id = lp.lesson_id
                   WHERE lp.student_id = 1
                     AND l.lesson_date = DATE '2030-01-07'
                     AND l.slot = 10
                     AND l.status = 'active') AS ogrenci_bos,
       EXISTS (SELECT 1 FROM teacher_subjects ts
               WHERE ts.teacher_id = 1 AND ts.subject_id = 1) AS hoca_bu_bransi_veriyor,
       NOT EXISTS (SELECT 1 FROM lessons l
                   WHERE l.teacher_id = 1
                     AND l.lesson_date = DATE '2030-01-07'
                     AND l.slot = 10
                     AND l.status = 'active') AS hoca_bos,
       (SELECT c.name
        FROM classrooms c
        WHERE NOT EXISTS (SELECT 1 FROM lessons l
                          WHERE l.classroom_id = c.classroom_id
                            AND l.lesson_date = DATE '2030-01-07'
                            AND l.slot = 10
                            AND l.status = 'active')
        ORDER BY c.name
        LIMIT 1) AS secilecek_sinif;

-- Adım 4: dersi ekle ("herhangi bir sınıf": ada göre ilk boş sınıf)
INSERT INTO lessons (teacher_id, subject_id, classroom_id, owner_student_id, lesson_date, slot, is_public)
SELECT 1, 1, c.classroom_id, 1, DATE '2030-01-07', 10, TRUE
FROM classrooms c
WHERE NOT EXISTS (SELECT 1 FROM lessons l
                  WHERE l.classroom_id = c.classroom_id
                    AND l.lesson_date = DATE '2030-01-07'
                    AND l.slot = 10
                    AND l.status = 'active')
ORDER BY c.name
LIMIT 1;

-- Adım 5: dersi açan öğrenciyi katılımcı olarak ekle
INSERT INTO lesson_participants (lesson_id, student_id)
SELECT l.lesson_id, l.owner_student_id
FROM lessons l
WHERE l.teacher_id = 1
  AND l.lesson_date = DATE '2030-01-07'
  AND l.slot = 10
  AND l.status = 'active';

COMMIT;

-- Sonuç: iki tablo da birer satır arttı, ders ve katılımcısı birlikte kaydedildi
SELECT 'A sonrası (COMMIT)' AS an,
       (SELECT COUNT(*) FROM lessons)             AS ders_sayisi,
       (SELECT COUNT(*) FROM lesson_participants) AS katilimci_sayisi;

SELECT l.lesson_id, l.lesson_date, l.slot, s.name AS brans, c.name AS sinif,
       u.full_name AS dersi_acan, COUNT(lp.student_id) AS katilimci
FROM lessons l
JOIN subjects s   ON s.subject_id = l.subject_id
JOIN classrooms c ON c.classroom_id = l.classroom_id
JOIN students st  ON st.student_id = l.owner_student_id
JOIN users u      ON u.user_id = st.user_id
LEFT JOIN lesson_participants lp ON lp.lesson_id = l.lesson_id
WHERE l.lesson_date = DATE '2030-01-07' AND l.slot = 10 AND l.teacher_id = 1
GROUP BY l.lesson_id, l.lesson_date, l.slot, s.name, c.name, u.full_name;


-- =====================================================================
-- B) İş kuralı: ödeme yapmamış öğrenci (ogrenci7) ders almak istiyor
-- =====================================================================
BEGIN;

-- Adım 1: ödeme kontrolü -> false. Uygulama burada durur ve ROLLBACK yapar;
-- adım 4 ve 5 hiç çalışmaz.
SELECT EXISTS (SELECT 1 FROM payments p WHERE p.student_id = 7) AS odeme_var;

ROLLBACK;

SELECT 'B sonrası (ROLLBACK, iş kuralı)' AS an,
       (SELECT COUNT(*) FROM lessons)             AS ders_sayisi,
       (SELECT COUNT(*) FROM lesson_participants) AS katilimci_sayisi;


-- =====================================================================
-- C) 1. adım başarılı, 2. adım kısıta takılıyor -> her şey geri alınır
--    ogrenci2, hoca2 ile 2030-01-07 11:00'e ders açıyor. Aynı anda (ikinci
--    INSERT) ogrenci3 de hoca2'nin AYNI saatine ders açmaya çalışıyor:
--    uq_teacher_slot buna izin vermez.
-- =====================================================================
BEGIN;

-- Adım 1: ogrenci2'nin dersi eklenir (başarılı)
INSERT INTO lessons (teacher_id, subject_id, classroom_id, owner_student_id, lesson_date, slot)
SELECT 2, 2, c.classroom_id, 2, DATE '2030-01-07', 11
FROM classrooms c
WHERE NOT EXISTS (SELECT 1 FROM lessons l
                  WHERE l.classroom_id = c.classroom_id
                    AND l.lesson_date = DATE '2030-01-07'
                    AND l.slot = 11
                    AND l.status = 'active')
ORDER BY c.name
LIMIT 1;

-- İşlemin içinden bakınca ders şu an görünüyor (henüz COMMIT edilmedi)
SELECT 'C içinde, 1. adımdan sonra' AS an,
       (SELECT COUNT(*) FROM lessons) AS ders_sayisi;

-- Adım 2: aynı öğretmen, aynı gün ve saat -> HATA (uq_teacher_slot)
INSERT INTO lessons (teacher_id, subject_id, classroom_id, owner_student_id, lesson_date, slot)
SELECT 2, 2, c.classroom_id, 3, DATE '2030-01-07', 11
FROM classrooms c
WHERE NOT EXISTS (SELECT 1 FROM lessons l
                  WHERE l.classroom_id = c.classroom_id
                    AND l.lesson_date = DATE '2030-01-07'
                    AND l.slot = 11
                    AND l.status = 'active')
ORDER BY c.name
LIMIT 1;

-- Hatadan sonra işlem "bozuk" durumdadır: bu komut da reddedilir
-- ("current transaction is aborted"). Tek çıkış ROLLBACK.
INSERT INTO lesson_participants (lesson_id, student_id)
SELECT l.lesson_id, l.owner_student_id
FROM lessons l
WHERE l.teacher_id = 2 AND l.lesson_date = DATE '2030-01-07' AND l.slot = 11;

ROLLBACK;

-- Sonuç: 1. adımda eklenen ders de geri alındı; sayılar A sonrası ile aynı
SELECT 'C sonrası (ROLLBACK, kısıt hatası)' AS an,
       (SELECT COUNT(*) FROM lessons)             AS ders_sayisi,
       (SELECT COUNT(*) FROM lesson_participants) AS katilimci_sayisi;

SELECT COUNT(*) AS hoca2_icin_kalan_ders
FROM lessons
WHERE teacher_id = 2 AND lesson_date = DATE '2030-01-07' AND slot = 11;


-- ---------------------------------------------------------------------
-- 4) Temizlik: A senaryosunda kaydedilen demo dersini sil (demo verisi temiz kalsın)
-- ---------------------------------------------------------------------
DELETE FROM lessons
WHERE lesson_date = DATE '2030-01-07' AND slot = 10 AND teacher_id = 1;

SELECT 'temizlik sonrası' AS an,
       (SELECT COUNT(*) FROM lessons)             AS ders_sayisi,
       (SELECT COUNT(*) FROM lesson_participants) AS katilimci_sayisi;
