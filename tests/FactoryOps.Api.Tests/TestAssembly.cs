using Xunit;

// 테스트 클래스마다 API를 띄우며 같은 빈 DB에 마이그레이션을 동시에 적용하면 실패하므로 병렬 실행을 끈다.
[assembly: CollectionBehavior(DisableTestParallelization = true)]
