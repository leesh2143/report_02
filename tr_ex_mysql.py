import threading
import time
import pymysql.cursors

# -----------------------------------------------------------
# 🛠️ 데이터베이스 연결 정보 설정 (사용 환경에 맞게 수정하세요)
# -----------------------------------------------------------
MYSQL_HOST = "10.254.0.59"
MYSQL_USER = "root"
MYSQL_PASSWORD = "1234"  # ⚠️ 실제 비밀번호로 변경하세요!
MYSQL_DB_NAME = "test_db"
TABLE_NAME = "accounts"
MYSQL_PORT = 3306


# -----------------------------------------------------------

def get_db_connection():
    """pymysql 연결 객체를 반환합니다."""
    # autocommit=False는 트랜잭션을 수동으로 관리할 수 있게 해줍니다.
    return pymysql.connect(
        host=MYSQL_HOST,
        user=MYSQL_USER,
        password=MYSQL_PASSWORD,
        database=MYSQL_DB_NAME,
        port=MYSQL_PORT,
        cursorclass=pymysql.cursors.DictCursor
    )


def execute_read_query(conn, sql):
    """읽기(SELECT) 쿼리를 실행하고 결과를 반환합니다."""
    cursor = conn.cursor()
    cursor.execute(sql)
    return cursor.fetchall()


def execute_write_query(conn, sql):
    """쓰기(UPDATE, INSERT, DELETE) 쿼리를 실행합니다."""
    cursor = conn.cursor()
    cursor.execute(sql)
    return cursor.rowcount


def setup_db():
    """테이블을 생성하고 초기 데이터를 삽입합니다."""
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(f"DROP TABLE IF EXISTS {TABLE_NAME};")
        cursor.execute(f"""
            CREATE TABLE {TABLE_NAME} (
                id INT PRIMARY KEY,
                balance INT,
                region VARCHAR(50)
            );
        """)

        cursor.execute(f"INSERT INTO {TABLE_NAME} (id, balance, region) VALUES (1, 100000, 'Seoul');")
        cursor.execute(f"INSERT INTO {TABLE_NAME} (id, balance, region) VALUES (2, 50000, 'Busan');")

        conn.commit()
        print(f"✅ 데이터베이스 설정 완료. ID 1 초기 잔액: 100,000")

    except Exception as e:
        print(f"❌ 데이터베이스 설정 중 오류 발생: {e}")
        conn.rollback()
    finally:
        conn.close()


# -----------------------------------------------------------
## 1. Dirty Read 재현 (READ UNCOMMITTED)
# -----------------------------------------------------------
def test_dirty_read_mysql():
    setup_db()
    print("\n" + "=" * 50)
    print("1️⃣ Dirty Read 테스트 (MySQL ISOLATION LEVEL: READ UNCOMMITTED)")
    print("=" * 50)

    def transaction_a():
        conn = get_db_connection()
        conn.cursor().execute("SET TRANSACTION ISOLATION LEVEL READ UNCOMMITTED;")
        try:
            print("[A-T1] 잔액 100000 -> 50000으로 업데이트 (COMMIT 전)")
            execute_write_query(conn, f"UPDATE {TABLE_NAME} SET balance = 50000 WHERE id = 1;")
            time.sleep(1)  # B가 읽을 시간을 줌

            print("[A-T3] 오류 발생 가정, ROLLBACK 실행")
            conn.rollback()
        finally:
            conn.close()

    def transaction_b():
        conn = get_db_connection()
        conn.cursor().execute("SET TRANSACTION ISOLATION LEVEL READ UNCOMMITTED;")
        try:
            time.sleep(0.5)

            result = execute_read_query(conn, f"SELECT balance FROM {TABLE_NAME} WHERE id = 1;")
            balance = result[0]['balance']
            print(f"[B-T2] 잔액 1차 조회 결과: {balance}")

            if balance == 50000:
                print("  🚨 Dirty Read 발생! B는 A가 롤백할 변경된 값(50000)을 읽었습니다.")
            else:
                print("  ✅ Dirty Read 방지 확인 (발생하지 않음)")
        finally:
            conn.close()

    t_a = threading.Thread(target=transaction_a)
    t_b = threading.Thread(target=transaction_b)
    t_a.start()
    t_b.start()
    t_a.join()
    t_b.join()


# -----------------------------------------------------------
## 2. Non-Repeatable Read 재현 (READ COMMITTED)
# -----------------------------------------------------------

def test_non_repeatable_read_mysql():
    setup_db()
    print("\n" + "=" * 50)
    print("2️⃣ Non-Repeatable Read 테스트 (MySQL ISOLATION LEVEL: READ COMMITTED)")
    print("=" * 50)

    def transaction_a():
        conn = get_db_connection()
        try:
            time.sleep(1)
            print("[A-T2] 잔액 100000 -> 200000으로 업데이트 후 COMMIT")
            execute_write_query(conn, f"UPDATE {TABLE_NAME} SET balance = 200000 WHERE id = 1;")
            conn.commit()
        finally:
            conn.close()

    def transaction_b():
        conn = get_db_connection()
        conn.cursor().execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED;")
        try:
            result1 = execute_read_query(conn, f"SELECT balance FROM {TABLE_NAME} WHERE id = 1;")
            balance1 = result1[0]['balance']
            print(f"[B-T1] 1차 조회 결과: {balance1}")

            time.sleep(1.5)

            result2 = execute_read_query(conn, f"SELECT balance FROM {TABLE_NAME} WHERE id = 1;")
            balance2 = result2[0]['balance']
            print(f"[B-T3] 2차 조회 결과: {balance2}")

            if balance1 != balance2:
                print(f"  ❗️ Non-Repeatable Read 발생: 트랜잭션 내에서 조회한 값이 달라짐. ({balance1} -> {balance2})")

            conn.commit()
        finally:
            conn.close()

    t_a = threading.Thread(target=transaction_a)
    t_b = threading.Thread(target=transaction_b)
    t_b.start()
    t_a.start()
    t_a.join()
    t_b.join()


# -----------------------------------------------------------
## 3. Phantom Read 재현 (REPEATABLE READ)
# -----------------------------------------------------------
def test_phantom_read_mysql():
    setup_db()
    print("\n" + "=" * 50)
    print("3️⃣ Phantom Read 테스트 (MySQL ISOLATION LEVEL: REPEATABLE READ)")
    print("=" * 50)

    def transaction_a():
        conn = get_db_connection()
        try:
            time.sleep(1)
            print("[A-T2] region='Seoul'인 새로운 계좌 (ID=3) 삽입 후 COMMIT")
            execute_write_query(conn, f"INSERT INTO {TABLE_NAME} (id, balance, region) VALUES (3, 70000, 'Seoul');")
            conn.commit()
        finally:
            conn.close()

    def transaction_b():
        conn = get_db_connection()
        conn.cursor().execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ;")
        try:
            result1 = execute_read_query(conn, f"SELECT id FROM {TABLE_NAME} WHERE region = 'Seoul';")
            count1 = len(result1)
            print(f"[B-T1] 1차 조회 결과 (Seoul 레코드 수): {count1}건")

            time.sleep(1.5)

            result2 = execute_read_query(conn, f"SELECT id FROM {TABLE_NAME} WHERE region = 'Seoul';")
            count2 = len(result2)
            print(f"[B-T3] 2차 조회 결과 (Seoul 레코드 수): {count2}건")

            if count1 != count2:
                print(f"  ❗️ Phantom Read 발생: 조회한 레코드 집합의 크기가 달라짐. ({count1}건 -> {count2}건)")

            conn.commit()
        finally:
            conn.close()

    t_a = threading.Thread(target=transaction_a)
    t_b = threading.Thread(target=transaction_b)
    t_b.start()
    t_a.start()
    t_a.join()
    t_b.join()


# -----------------------------------------------------------
## 4. 모든 문제 방지 확인 (SERIALIZABLE)
# -----------------------------------------------------------

def test_serializable_mysql():
    setup_db()
    print("\n" + "=" * 50)
    print("4️⃣ 모든 문제 방지 확인 (MySQL ISOLATION LEVEL: SERIALIZABLE)")
    print("=" * 50)

    def transaction_a():
        conn = get_db_connection()
        try:
            time.sleep(1)
            print("[A] region='Seoul'인 새로운 계좌 (ID=3) 삽입 시도")

            execute_write_query(conn, f"INSERT INTO {TABLE_NAME} (id, balance, region) VALUES (3, 70000, 'Seoul');")
            conn.commit()
            print("[A] 삽입 완료 및 COMMIT")
        except Exception as e:
            print(f"[A] ❌ SERIALIZABLE 에러 발생: {e}. ROLLBACK")
            conn.rollback()
        finally:
            conn.close()

    def transaction_b():
        conn = get_db_connection()
        conn.cursor().execute("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;")
        try:
            result1 = execute_read_query(conn, f"SELECT id FROM {TABLE_NAME} WHERE region = 'Seoul';")
            count1 = len(result1)
            print(f"[B-T1] 1차 조회 결과 (Seoul 레코드 수): {count1}건")

            time.sleep(2)

            result2 = execute_read_query(conn, f"SELECT id FROM {TABLE_NAME} WHERE region = 'Seoul';")
            count2 = len(result2)
            print(f"[B-T2] 2차 조회 결과 (Seoul 레코드 수): {count2}건")

            if count1 == count2:
                print("  ✅ SERIALIZABLE 성공: 트랜잭션 내에서 레코드 집합 크기가 동일하게 유지되었습니다.")
            else:
                print("  ❌ SERIALIZABLE 실패: 집합 크기가 달라졌습니다. (비정상)")

            conn.commit()
        finally:
            conn.close()

    t_a = threading.Thread(target=transaction_a)
    t_b = threading.Thread(target=transaction_b)

    t_b.start()
    t_a.start()
    t_a.join()
    t_b.join()


if __name__ == "__main__":
    try:
        test_dirty_read_mysql()
        test_non_repeatable_read_mysql()
        test_phantom_read_mysql()
        test_serializable_mysql()

    except Exception as e:
        print(f"\n❌ 전체 실행 중 치명적인 오류 발생: {e}")