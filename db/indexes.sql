-- =====================================================================
-- indexes.sql  -  Performans index'leri
-- schema.sql + seed.sql'den sonra (ölçüm veritabanında perf_data.sql'den de sonra):
--   psql -d dershane -f indexes.sql
--
-- Neden bu üçü:
--   PostgreSQL her PRIMARY KEY ve UNIQUE kısıtı için otomatik index açar (pk_*, uq_*),
--   ama FOREIGN KEY sütunları için açmaz. Uygulama dersleri tarihe ve öğretmene göre,
--   katılımcıları öğrenciye göre arıyor; bu üç sütuna sade (B-tree) index konur.
--   Önce/sonra ölçümleri: explain_analysis.sql.
--
-- Ders notları: index ve EXPLAIN, Lecture 1-9'da işlenmedi; ama ödev şartı bunları
-- istiyor. Bu yüzden yalnız en sade biçim kullanıldı: tek sütunlu CREATE INDEX
-- (kısmi / ifade / çok sütunlu index ve ek seçenek yok).
-- Bir kez çalıştırılır (index zaten varsa "already exists" hatası verir).
-- =====================================================================

-- Günlük program (müdür), "Ders Al" gün listeleri, tarih aralıkları.
CREATE INDEX ix_lessons_lesson_date
    ON lessons (lesson_date);

-- Öğrencinin dersleri (Derslerim) ve "dersi olmayan öğrenci" kontrolü.
-- Birincil anahtar (lesson_id, student_id) lesson_id ile başladığı için
-- student_id'ye göre aramada kullanılamaz.
CREATE INDEX ix_lesson_participants_student
    ON lesson_participants (student_id);

-- Öğretmenin dersleri (öğretmen sayfası). uq_teacher_slot da teacher_id ile başlar
-- ama yalnız AKTİF dersleri içerir (WHERE status = 'active'); öğretmen sayfası
-- iptal edilen dersleri de listeler.
CREATE INDEX ix_lessons_teacher
    ON lessons (teacher_id);

-- İstatistikleri güncelle (planlayıcı yeni index'leri hesaba katsın).
ANALYZE lessons;
ANALYZE lesson_participants;
