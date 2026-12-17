-- =====================================================================
-- V001__create_schema.sql
-- Dershane (Özel Ders) Yönetim Sistemi - PostgreSQL şeması
-- Lecture 9: Versioned migration -> tek mantıksal değişiklik (ilk şema),
--            transaction içinde (BEGIN / COMMIT), bir kez uygulanır.
-- 9 tablo | 2 adet M:N (teacher_subjects, lesson_participants) | 3NF
-- =====================================================================

BEGIN;

-- ---------------------------------------------------------------------
-- 1) users  (Strong Entity)
--    Giriş bilgileri + rol. Rol yalnızca 3 değerden biri olabilir.
--    PK: user_id (Surrogate Key)   Alternate Key: email (UNIQUE)
-- ---------------------------------------------------------------------
CREATE TABLE users (
    user_id        SERIAL       NOT NULL,
    email          VARCHAR(120) NOT NULL,
    password_hash  TEXT         NOT NULL,   -- şifre düz metin değil, hash'li saklanır
    full_name      VARCHAR(100) NOT NULL,
    role           VARCHAR(10)  NOT NULL,
    created_at     TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT pk_users       PRIMARY KEY (user_id),
    CONSTRAINT uq_users_email UNIQUE (email),
    CONSTRAINT chk_users_role CHECK (role IN ('student', 'teacher', 'principal'))
);

-- ---------------------------------------------------------------------
-- 2) students  (Strong Entity)
--    users ile 1:1 ilişki: her öğrenci tam olarak bir kullanıcıdır.
--    1:1 için FK sütununa UNIQUE konur.
--    Kullanıcı silinirse profili de silinir (CASCADE).
-- ---------------------------------------------------------------------
CREATE TABLE students (
    student_id   SERIAL       NOT NULL,
    user_id      INTEGER      NOT NULL,
    phone        VARCHAR(20),
    grade_level  INTEGER,

    CONSTRAINT pk_students       PRIMARY KEY (student_id),
    CONSTRAINT uq_students_user  UNIQUE (user_id),
    CONSTRAINT fk_students_user  FOREIGN KEY (user_id)
        REFERENCES users (user_id) ON DELETE CASCADE,
    CONSTRAINT chk_grade_level   CHECK (grade_level BETWEEN 1 AND 12)
);

-- ---------------------------------------------------------------------
-- 3) teachers  (Strong Entity)
--    users ile 1:1 ilişki. Öğretmeni müdür ekler (kayıt sayfası yok).
-- ---------------------------------------------------------------------
CREATE TABLE teachers (
    teacher_id  SERIAL   NOT NULL,
    user_id     INTEGER  NOT NULL,
    phone       VARCHAR(20),
    hired_on    DATE     NOT NULL DEFAULT CURRENT_DATE,

    CONSTRAINT pk_teachers       PRIMARY KEY (teacher_id),
    CONSTRAINT uq_teachers_user  UNIQUE (user_id),
    CONSTRAINT fk_teachers_user  FOREIGN KEY (user_id)
        REFERENCES users (user_id) ON DELETE CASCADE
);

-- ---------------------------------------------------------------------
-- 4) subjects  (Strong Entity)
--    Branşlar (Matematik, Fizik ...). Branş adı benzersiz.
-- ---------------------------------------------------------------------
CREATE TABLE subjects (
    subject_id  SERIAL       NOT NULL,
    name        VARCHAR(60)  NOT NULL,

    CONSTRAINT pk_subjects      PRIMARY KEY (subject_id),
    CONSTRAINT uq_subjects_name UNIQUE (name)
);

-- ---------------------------------------------------------------------
-- 5) teacher_subjects  (M:N: Öğretmen <-> Branş, Associative Entity)
--    Bir öğretmen birden fazla branş verebilir,
--    bir branşı birden fazla öğretmen verebilir.
--    PK: Composite Key (teacher_id, subject_id)
--    Öğretmen silinirse satırları da silinir (CASCADE).
--    Branş silinmeye çalışılırsa ve bir öğretmene bağlıysa engellenir (RESTRICT).
-- ---------------------------------------------------------------------
CREATE TABLE teacher_subjects (
    teacher_id  INTEGER NOT NULL,
    subject_id  INTEGER NOT NULL,

    CONSTRAINT pk_teacher_subjects PRIMARY KEY (teacher_id, subject_id),
    CONSTRAINT fk_ts_teacher FOREIGN KEY (teacher_id)
        REFERENCES teachers (teacher_id) ON DELETE CASCADE,
    CONSTRAINT fk_ts_subject FOREIGN KEY (subject_id)
        REFERENCES subjects (subject_id) ON DELETE CASCADE
);

-- ---------------------------------------------------------------------
-- 6) classrooms  (Strong Entity)
--    capacity: açık derste en fazla katılımcı sayısı (en az 1).
-- ---------------------------------------------------------------------
CREATE TABLE classrooms (
    classroom_id  SERIAL       NOT NULL,
    name          VARCHAR(30)  NOT NULL,
    capacity      INTEGER      NOT NULL,

    CONSTRAINT pk_classrooms      PRIMARY KEY (classroom_id),
    CONSTRAINT uq_classrooms_name UNIQUE (name),
    CONSTRAINT chk_capacity       CHECK (capacity >= 1)
);

-- ---------------------------------------------------------------------
-- 7) lessons
--    Her ders 60 dakikadır. slot = başlangıç saati (9..19 => 09:00-20:00).
--    Bir ders: bir öğretmen + bir branş + bir sınıf + dersi açan öğrenci.
--    Dersi iptal edince satır silinmez, status = 'cancelled' olur.
-- ---------------------------------------------------------------------
CREATE TABLE lessons (
    lesson_id         SERIAL       NOT NULL,
    teacher_id        INTEGER      NOT NULL,
    subject_id        INTEGER      NOT NULL,
    classroom_id      INTEGER      NOT NULL,
    owner_student_id  INTEGER      NOT NULL,   -- dersi açan öğrenci
    lesson_date       DATE         NOT NULL,
    slot              INTEGER      NOT NULL,
    status            VARCHAR(10)  NOT NULL DEFAULT 'active',
    is_public         BOOLEAN      NOT NULL DEFAULT FALSE,
    created_at        TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    cancelled_at      TIMESTAMP,

    CONSTRAINT pk_lessons PRIMARY KEY (lesson_id),
    

    -- Referential Integrity (Foreign Key'ler)
    CONSTRAINT fk_lessons_classroom FOREIGN KEY (classroom_id)
        REFERENCES classrooms (classroom_id) ON DELETE RESTRICT,
    CONSTRAINT fk_lessons_owner FOREIGN KEY (owner_student_id)
        REFERENCES students (student_id) ON DELETE RESTRICT,

    -- "Hoca, vermediği branştan ders veremez" kuralı:
    -- (teacher_id, subject_id) çifti teacher_subjects tablosunda var olmalı.
    -- Bu bir bileşik (composite) Foreign Key'dir.
    CONSTRAINT fk_lessons_teacher_subject FOREIGN KEY (teacher_id, subject_id)
        REFERENCES teacher_subjects (teacher_id, subject_id) ON DELETE RESTRICT,

    -- Domain Constraint'ler
    CONSTRAINT chk_lessons_slot   CHECK (slot BETWEEN 9 AND 19),
    CONSTRAINT chk_lessons_status CHECK (status IN ('active', 'cancelled')),
    CONSTRAINT chk_lessons_not_sunday CHECK ((lesson_date - DATE '2023-01-02') % 7 <> 6),

    -- Durum ile iptal zamanı tutarlı olmalı:
    --   aktif ders  -> cancelled_at BOŞ
    --   iptal ders  -> cancelled_at DOLU
    CONSTRAINT chk_cancel_time CHECK (
           (status = 'active'    AND cancelled_at IS NULL)
        OR (status = 'cancelled' AND cancelled_at IS NOT NULL)
    )
);

-- Çakışma engelleme: aynı gün + aynı saatte
--   * aynı hoca tek aktif derse girebilir
--   * aynı sınıfta tek aktif ders olabilir
-- WHERE status = 'active' sayesinde iptal edilen ders slotu serbest bırakır.
-- (Not: Kısmi (partial) UNIQUE INDEX, ders notlarında geçmeyen tek yapı.
--  Sebebi: düz UNIQUE kullanırsak iptal edilmiş ders de slotu kilitlerdi.)
CREATE UNIQUE INDEX uq_teacher_slot
    ON lessons (teacher_id, lesson_date, slot)
    WHERE status = 'active';

CREATE UNIQUE INDEX uq_classroom_slot
    ON lessons (classroom_id, lesson_date, slot)
    WHERE status = 'active';

-- ---------------------------------------------------------------------
-- 8) lesson_participants  (M:N: Öğrenci <-> Ders, Associative Entity)
--    Bir ders birden fazla öğrenci alabilir (açık ders),
--    bir öğrenci birden fazla derse girebilir.
--    Dersi açan öğrenci de bu tabloda kayıtlıdır.
--    PK: Composite Key (lesson_id, student_id) -> aynı öğrenci aynı derse
--    iki kez yazılamaz.
-- ---------------------------------------------------------------------
CREATE TABLE lesson_participants (
    lesson_id   INTEGER    NOT NULL,
    student_id  INTEGER    NOT NULL,
    joined_at   TIMESTAMP  NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT pk_lesson_participants PRIMARY KEY (lesson_id, student_id),
    CONSTRAINT fk_lp_lesson FOREIGN KEY (lesson_id)
        REFERENCES lessons (lesson_id) ON DELETE CASCADE,
    CONSTRAINT fk_lp_student FOREIGN KEY (student_id)
        REFERENCES students (student_id) ON DELETE CASCADE
);

-- ---------------------------------------------------------------------
-- 9) payments
--    Sadece tek seferlik kayıt ücreti. Öğrenci başına en fazla 1 kayıt
--    (student_id UNIQUE). Ücret 1.500 TL, ödeme simüle edilir.
-- ---------------------------------------------------------------------
CREATE TABLE payments (
    payment_id  SERIAL         NOT NULL,
    student_id  INTEGER        NOT NULL,
    amount      NUMERIC(10,2)  NOT NULL,   -- para değerinde NUMERIC kullanılır

    CONSTRAINT pk_payments         PRIMARY KEY (payment_id),
    CONSTRAINT uq_payments_student UNIQUE (student_id),
    CONSTRAINT fk_payments_student FOREIGN KEY (student_id)
        REFERENCES students (student_id) ON DELETE CASCADE,
    CONSTRAINT chk_payments_amount CHECK (amount > 0)
);

-- ---------------------------------------------------------------------
-- 3NF notu ve bilinçli tekrarlar (raporda gerekçelendirilecek)
--   * lessons.owner_student_id: dersi açan, lesson_participants içinde de
--     bulunur. Tutma sebebi: dersin sahibini ve iptal yetkisini ayırt etmek.
--   * lessons.status ile cancelled_at: biri diğerini yansıtır; CHECK ile
--     tutarlılığı garanti edilir. Silmek yerine iptal edilmiş dersi
--     geçmiş olarak saklamak için bilinçli seçildi.
--   * payments.amount: ücret sabit 1.500 TL olsa da fiyat değişirse eski
--     ödemeler bozulmasın diye satırda saklanır.
-- ---------------------------------------------------------------------

COMMIT;